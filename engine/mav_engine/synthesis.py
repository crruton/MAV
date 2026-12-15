"""Сервис синтеза: от текста и голоса до готового звука.

Здесь всё, что одинаково для любого бэкенда:

1. Голос → основа, настройки, сдвиг высоты, тембр записи.
2. Текст → SSML → словарь → нормализация → фразы.
3. Фраза → бэкенд → сдвиг высоты.
4. Склейка с паузами → тембр → громкость → ограничитель.
5. Очередь: не больше `MAV_WORKERS` синтезов одновременно (ADR-0013).
6. Кэш готовых файлов на диске.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

import numpy as np

from . import __version__, audio, dictionary, engines, metrics, models, ssml, voice_match, voices
from .backends import BaseBackend, all_voices, get_backend
from .config import settings
from .text.pipeline import prepare

log = logging.getLogger("mav_engine.synthesis")

# Пределы сдвига высоты: дальше пересчёт частоты звучит неестественно.
RATIO_MIN, RATIO_MAX = 0.7, 1.45
# Фраза для измерения тона встроенного голоса.
CALIBRATION = "Мама мыла раму. Море волнуется раз, море волнуется два."


class Busy(RuntimeError):
    """Очередь полна или ожидание слота истекло."""

    def __init__(self, message: str, retry_after: int = 5) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class VoiceNotFound(KeyError):
    pass


@dataclass
class Resolved:
    """Голос, готовый к синтезу."""

    voice_id: str
    name: str
    base: str
    settings: voices.VoiceSettings
    ratio: float = 1.0
    bands: list[float] | None = None
    cloned: bool = False
    kind: str = "builtin"
    stamp: str = ""
    license: str = ""
    commercial: bool = True
    engine: str = engines.DEFAULT_ENGINE
    reference_path: str | None = None
    reference_text: str | None = None
    extra: dict = field(default_factory=dict)


@dataclass
class Result:
    audio: np.ndarray
    rate: int
    voice: Resolved
    segments: int
    accent_applied: bool
    elapsed_sec: float

    @property
    def duration_sec(self) -> float:
        return len(self.audio) / float(self.rate) if self.rate else 0.0


class Gate:
    """Ограничение параллельных синтезов с очередью."""

    def __init__(self) -> None:
        self._sem = threading.BoundedSemaphore(settings.workers)
        self._lock = threading.Lock()
        self.waiting = 0
        self.active = 0

    @contextmanager
    def slot(self):
        with self._lock:
            if self.waiting >= settings.queue_limit and self.active >= settings.workers:
                metrics.inc("mav_queue_rejected_total")
                raise Busy("Сервис занят: очередь синтеза заполнена. Повторите позже.")
            self.waiting += 1
        started = time.perf_counter()
        try:
            acquired = self._sem.acquire(timeout=settings.queue_timeout)
        finally:
            with self._lock:
                self.waiting -= 1
        metrics.observe("mav_queue_wait_seconds", time.perf_counter() - started)
        if not acquired:
            metrics.inc("mav_queue_rejected_total")
            raise Busy("Сервис занят: синтез не начался вовремя. Повторите позже.", 15)
        with self._lock:
            self.active += 1
        try:
            yield
        finally:
            with self._lock:
                self.active -= 1
            self._sem.release()


class Synthesizer:
    def __init__(self) -> None:
        self.gate = Gate()
        self._f0_lock = threading.Lock()
        metrics.gauge("mav_queue_waiting", lambda: self.gate.waiting)
        metrics.gauge("mav_synth_active", lambda: self.gate.active)

    @property
    def backend(self) -> BaseBackend:
        return get_backend(settings.default_backend)

    def backend_for(self, voice_id: str) -> BaseBackend:
        """Бэкенд по id голоса. Префикс `qwen3:` и подобные задают движок."""
        if settings.default_backend == "stub":
            return get_backend("stub")
        return get_backend(engines.engine_of_voice(voice_id))

    # --- голоса ------------------------------------------------------------

    def _voice_catalog(self):
        """Голоса для выбора. Заглушка в тестах подменяет весь каталог."""
        if settings.default_backend == "stub":
            return get_backend("stub").voices()
        return all_voices()

    def builtin_ids(self) -> list[str]:
        return [v.id for v in self._voice_catalog()]

    def default_voice(self) -> str:
        ids = self.builtin_ids()
        if settings.default_voice in ids:
            return settings.default_voice
        if models.DEFAULT_VOICE in ids:
            return models.DEFAULT_VOICE
        return ids[0]

    def list_voices(self) -> list[dict]:
        out = []
        for voice in self._voice_catalog():
            backend = self.backend_for(voice.id)
            license_name, commercial = engines.license_of(voice.engine or engines.engine_of_voice(voice.id), voice.id)
            spec = models.CATALOG.get(voice.id)
            engine_spec = engines.CATALOG.get(voice.engine or engines.engine_of_voice(voice.id))
            out.append({
                "id": voice.id,
                "name": voice.name,
                "kind": "builtin",
                "gender": voice.gender,
                "description": voice.description,
                "language": "ru",
                "engine": voice.engine or engines.engine_of_voice(voice.id),
                "installed": backend.installed(voice.id),
                "size_mb": spec.size_mb if spec else (engine_spec.size_mb if engine_spec else 0),
                "license": license_name,
                "commercial": commercial,
                "settings": voices.builtin_settings(voice.id).model_dump(),
            })
        for profile in voices.list_profiles():
            base = profile["settings"].get("base_voice", "auto")
            license_name, commercial = voices.license_of(base)
            item = voices.public(profile)
            item.update({
                "id": f"{voices.CUSTOM_PREFIX}{profile['id']}",
                "profile_id": profile["id"],
                "gender": "",
                "description": "Подстройка под запись" if profile["kind"] == "clone" else "Пресет",
                "language": "ru",
                "engine": engines.engine_of_voice(base) if base != "auto" else engines.DEFAULT_ENGINE,
                "installed": True,
                "size_mb": 0,
                "license": license_name,
                "commercial": commercial,
            })
            out.append(item)
        return out

    def base_f0(self, voice: str) -> float:
        """Основной тон встроенного голоса. Измеряется один раз."""
        backend = self.backend_for(voice)
        cache = settings.model_dir / f"voice-f0-{backend.name}.json"
        with self._f0_lock:
            try:
                known = json.loads(cache.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                known = {}
            if voice not in known:
                sound, rate = backend.speak(CALIBRATION, voice)
                known[voice] = voice_match.median_f0(sound, rate)
                try:
                    cache.write_text(json.dumps(known), encoding="utf-8")
                except OSError:
                    pass
            return float(known[voice])

    def resolve(self, voice_id: str) -> Resolved:
        ids = self.builtin_ids()
        if voice_id in voices.OPENAI_VOICES or voice_id in ("", "default"):
            voice_id = self.default_voice()

        if not voices.is_custom(voice_id):
            if voice_id not in ids:
                raise VoiceNotFound(voice_id)
            engine_id = engines.engine_of_voice(voice_id)
            backend = self.backend_for(voice_id)
            name = next(v.name for v in backend.voices() if v.id == voice_id)
            voice_settings = voices.builtin_settings(voice_id)
            license_name, commercial = engines.license_of(engine_id, voice_id)
            return Resolved(
                voice_id=voice_id, name=name, base=voice_id, settings=voice_settings,
                ratio=_ratio(voice_settings.pitch), stamp=voice_settings.model_dump_json(),
                license=license_name, commercial=commercial, engine=engine_id,
            )

        try:
            profile = voices.read_profile(voices.custom_id(voice_id))
        except KeyError as exc:
            raise VoiceNotFound(voice_id) from exc
        voices.require_consent(profile)
        voice_settings = voices.VoiceSettings(**profile["settings"])
        resolved = Resolved(
            voice_id=voice_id, name=profile["name"], base=voice_settings.base_voice,
            settings=voice_settings, kind=profile["kind"], cloned=profile["kind"] == "clone",
            stamp=f"{profile['id']}:{profile['updated_at']}:{voice_settings.model_dump_json()}",
            extra={"profile_id": profile["id"]},
        )
        if profile["kind"] == "clone":
            reference = profile["reference"]
            folder = voices._folder(profile["id"])
            resolved.reference_path = str(folder / "reference.wav")
            if resolved.base == "auto" or resolved.base not in ids:
                # Подстройка по тону — только для движков без готового клона.
                bundled = [v for v in ids if engines.engine_of_voice(v) == engines.DEFAULT_ENGINE]
                candidates = [v for v in bundled if self.backend_for(v).installed(v)] or bundled
                bases = {v: self.base_f0(v) for v in candidates} if reference.get("f0") else {}
                resolved.base = (
                    voice_match.pick_base(reference["f0"], bases) if bases else candidates[0]
                )
            ratio = 1.0
            if voice_settings.pitch_match and reference.get("f0"):
                base = self.base_f0(resolved.base)
                if base > 0:
                    ratio = reference["f0"] / base
            resolved.ratio = float(np.clip(ratio * 2 ** (voice_settings.pitch / 12), RATIO_MIN, RATIO_MAX))
            resolved.bands = reference.get("bands")
        else:
            if resolved.base not in ids:
                raise VoiceNotFound(resolved.base)
            resolved.ratio = _ratio(voice_settings.pitch)
        resolved.engine = engines.engine_of_voice(resolved.base)
        resolved.license, resolved.commercial = voices.license_of(resolved.base)
        return resolved

    # --- текст -------------------------------------------------------------

    def plan(self, text: str, voices: tuple[str, ...] = ()) -> tuple[list[tuple[str, object]], bool]:
        """Текст → список ("say", (фраза, темп)) и ("pause", мс).

        voices — голос и его основа: для записей словаря отдельных голосов.
        """
        items = ssml.parse(text) if ssml.is_ssml(text) else [ssml.Speech(text)]
        steps: list[tuple[str, object]] = []
        accent_applied = False
        for item in items:
            if isinstance(item, ssml.Pause):
                steps.append(("pause", item.ms))
                continue
            prepared = prepare(item.text, voices=voices)
            accent_applied = accent_applied or prepared.accent_applied
            steps.extend(("say", (segment, item.rate)) for segment in prepared.segments)
        return steps, accent_applied

    # --- звук --------------------------------------------------------------

    def _say(self, voice: Resolved, segment: str, rate_mul: float) -> tuple[np.ndarray, int]:
        s = voice.settings
        backend = self.backend_for(voice.base)
        # Пересчёт частоты укорачивает звук в ratio раз: говорим медленнее.
        speed = float(np.clip(s.speed * rate_mul, 0.25, 4.0)) / voice.ratio
        sound, rate = backend.speak(
            segment, voice.base, speed=speed, expressiveness=s.expressiveness, rhythm=s.rhythm,
            reference=voice.reference_path if backend.needs_reference else None,
            reference_text=voice.reference_text if backend.needs_reference else None,
        )
        if sound.size == 0:
            raise RuntimeError("Движок вернул пустой звук. Повторите запрос.")
        return voice_match.resample(sound, voice.ratio), rate

    def _finish(self, voice: Resolved, sound: np.ndarray, rate: int) -> np.ndarray:
        s = voice.settings
        sound = voice_match.equalize(
            sound, rate, voice.bands, strength=s.timbre_match if voice.bands else 0.0,
            tilt_db=s.brightness_db,
        )
        if s.normalize:
            sound = audio.normalize_loudness(sound, rate)
        return audio.limit(audio.gain(sound, s.volume_db))

    def _chunks(self, voice: Resolved, steps) -> Iterator[tuple[np.ndarray, int]]:
        rate = self.backend_for(voice.base).sample_rate(voice.base)
        said = False
        for kind, value in steps:
            if kind == "pause":
                yield audio.silence(rate, int(value)), rate
                said = False
                continue
            segment, rate_mul = value
            sound, rate = self._say(voice, segment, rate_mul)
            if said and voice.settings.sentence_pause_ms:
                yield audio.silence(rate, voice.settings.sentence_pause_ms), rate
            yield sound, rate
            said = True

    def render(self, text: str, voice_id: str, overrides: dict | None = None) -> Result:
        started = time.perf_counter()
        voice = self._with_overrides(self.resolve(voice_id), overrides)
        steps, accent_applied = self.plan(text, (voice.voice_id, voice.base))
        if not any(kind == "say" for kind, _ in steps):
            raise ValueError("В тексте нечего озвучивать.")
        with self.gate.slot():
            parts, rate = [], self.backend_for(voice.base).sample_rate(voice.base)
            for sound, rate in self._chunks(voice, steps):
                parts.append(sound)
            sound = np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)
            sound = self._finish(voice, sound, rate)
        elapsed = time.perf_counter() - started
        result = Result(sound, rate, voice, sum(k == "say" for k, _ in steps), accent_applied, elapsed)
        _record(result, len(text))
        return result

    def stream(self, text: str, voice_id: str, overrides: dict | None = None):
        """Готовый голос и генератор фрагментов (звук, частота) по фразам.

        Голос и разметка проверяются до первого байта: ошибки уходят обычным
        ответом, а не обрывом потока.
        """
        voice = self._with_overrides(self.resolve(voice_id), overrides)
        steps, _ = self.plan(text, (voice.voice_id, voice.base))
        if not any(kind == "say" for kind, _ in steps):
            raise ValueError("В тексте нечего озвучивать.")
        rate = self.backend_for(voice.base).sample_rate(voice.base)

        def generate():
            started = time.perf_counter()
            total = 0
            pending = np.zeros(0, dtype=np.float32)
            with self.gate.slot():
                for sound, chunk_rate in self._chunks(voice, steps):
                    if not np.any(sound):
                        # Паузу отдаём вместе со следующей фразой: меньше кусков.
                        pending = np.concatenate([pending, sound])
                        continue
                    sound = np.concatenate([pending, self._finish(voice, sound, chunk_rate)])
                    pending = np.zeros(0, dtype=np.float32)
                    total += len(sound)
                    yield sound, chunk_rate
                if len(pending):
                    total += len(pending)
                    yield pending, rate
            metrics.observe("mav_synth_seconds", time.perf_counter() - started)
            metrics.inc("mav_audio_seconds_total", total / rate)

        return voice, rate, generate()

    def _with_overrides(self, voice: Resolved, overrides: dict | None) -> Resolved:
        if not overrides:
            return voice
        voice.settings = voices.merge(voice.settings.model_dump(), overrides)
        if voice.kind == "builtin" or not voice.bands:
            voice.ratio = _ratio(voice.settings.pitch)
        voice.stamp += json.dumps(overrides, sort_keys=True)
        return voice

    # --- кэш ---------------------------------------------------------------

    def render_encoded(
        self, text: str, voice_id: str, fmt: str, overrides: dict | None = None
    ) -> tuple[bytes, Resolved, float, bool]:
        """Готовый файл. Повтор того же запроса берётся из кэша."""
        voice = self._with_overrides(self.resolve(voice_id), overrides)
        backend_name = self.backend_for(voice.base).name
        key = hashlib.sha256(
            json.dumps(
                [__version__, backend_name, voice.base, voice.voice_id, voice.stamp,
                 dictionary.version(), fmt, text],
                ensure_ascii=False,
            ).encode()
        ).hexdigest()
        path = settings.cache_dir / f"{key}.{fmt}"
        meta = settings.cache_dir / f"{key}.json"
        if settings.cache_mb and path.is_file() and meta.is_file():
            try:
                duration = json.loads(meta.read_text(encoding="utf-8"))["duration_sec"]
                data = path.read_bytes()
                path.touch()
                metrics.inc("mav_cache_total", result="hit")
                return data, voice, duration, True
            except (OSError, ValueError, KeyError):
                pass
        metrics.inc("mav_cache_total", result="miss")
        result = self.render(text, voice_id, overrides)
        data = audio.encode(
            result.audio, result.rate, fmt,
            comment=audio.CLONED_MARK if voice.cloned else audio.SYNTHETIC_MARK,
        )
        if settings.cache_mb:
            try:
                path.write_bytes(data)
                meta.write_text(json.dumps({"duration_sec": result.duration_sec}), encoding="utf-8")
                _prune_cache()
            except OSError as exc:
                log.warning("Кэш недоступен: %s", exc)
        return data, voice, result.duration_sec, False

    def phonemes(self, text: str, voice_id: str) -> list[str]:
        voice = self.resolve(voice_id)
        steps, _ = self.plan(text, (voice.voice_id, voice.base))
        out = []
        backend = self.backend_for(voice.base)
        for kind, value in steps:
            if kind == "say":
                out.extend(backend.phonemize(value[0], voice.base))
        return out


def _ratio(semitones: float) -> float:
    return float(np.clip(2 ** (semitones / 12), RATIO_MIN, RATIO_MAX))


def _record(result: Result, chars: int) -> None:
    metrics.observe("mav_synth_seconds", result.elapsed_sec)
    metrics.inc("mav_audio_seconds_total", result.duration_sec)
    metrics.inc("mav_chars_total", chars)


_prune_lock = threading.Lock()


def _prune_cache() -> None:
    """Удалить самые старые файлы, если кэш больше MAV_CACHE_MB."""
    limit = settings.cache_mb * 1024 * 1024
    with _prune_lock:
        files = [p for p in settings.cache_dir.iterdir() if p.is_file()]
        total = sum(p.stat().st_size for p in files)
        if total <= limit:
            return
        for path in sorted(files, key=lambda p: p.stat().st_mtime):
            if total <= limit * 0.8:
                break
            total -= path.stat().st_size
            path.unlink(missing_ok=True)


synthesizer = Synthesizer()
