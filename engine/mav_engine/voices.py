"""Голоса и их настройки.

Три вида голосов:

| Вид | Откуда | Что меняется |
|---|---|---|
| `builtin` | модель в каталоге | только настройки |
| `preset` | копия встроенного голоса | имя, основа, настройки |
| `clone` | запись голоса с согласием | имя, основа, настройки, запись |

Настройки встроенных голосов — в `<данные>/voice-settings.json`. Свои голоса —
папки `<данные>/voices/<id>/` с `profile.json` и, у `clone`, `reference.wav`.
ADR-0012 и ADR-0007.
"""

from __future__ import annotations

import io
import json
import re
import shutil
import threading
import uuid

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import audio, store, voice_match
from .config import settings

CUSTOM_PREFIX = "custom:"
REFERENCE_MAX_SEC = 90.0
REFERENCE_MIN_SPEECH_SEC = 3.0
REFERENCE_MAX_BYTES = 30 * 1024 * 1024
MAX_PROFILES = 500

# Имена голосов OpenAI: приложения, написанные под OpenAI, работают без правок.
OPENAI_VOICES = {
    "alloy", "ash", "ballad", "coral", "echo", "fable", "nova",
    "onyx", "sage", "shimmer", "verse", "marin", "cedar",
}

_lock = threading.Lock()


class ConsentError(ValueError):
    """Свой голос без подтверждённого согласия. ADR-0007."""


class VoiceSettings(BaseModel):
    """Настройки голоса. Значения по умолчанию — как у модели."""

    model_config = ConfigDict(extra="forbid")

    speed: float = Field(1.0, ge=0.5, le=2.0, description="Темп")
    pitch: float = Field(0.0, ge=-6, le=6, description="Высота, полутона")
    expressiveness: float = Field(0.667, ge=0, le=1.2, description="Выразительность интонации")
    rhythm: float = Field(0.8, ge=0, le=1.5, description="Живость ритма")
    volume_db: float = Field(0.0, ge=-12, le=12, description="Громкость, дБ")
    sentence_pause_ms: int = Field(250, ge=0, le=2000, description="Пауза между фразами, мс")
    brightness_db: float = Field(0.0, ge=-6, le=6, description="Тембр: минус глуше, плюс ярче")
    normalize: bool = Field(True, description="Выравнивать громкость")
    # Для своих голосов.
    base_voice: str = Field("auto", max_length=40, description="Основа: auto или id встроенного")
    timbre_match: float = Field(0.8, ge=0, le=1, description="Сила подстройки тембра")
    pitch_match: bool = Field(True, description="Подстраивать высоту под запись")


def merge(current: dict | None, patch: dict | None) -> VoiceSettings:
    data = dict(current or {})
    data.update({k: v for k, v in (patch or {}).items() if v is not None})
    return VoiceSettings(**data)


def is_custom(voice_id: str) -> bool:
    return voice_id.startswith(CUSTOM_PREFIX)


def custom_id(voice_id: str) -> str:
    return voice_id[len(CUSTOM_PREFIX):]


# --- Встроенные голоса -----------------------------------------------------


def _overrides_path():
    return settings.data_dir / "voice-settings.json"


def builtin_overrides() -> dict:
    try:
        data = json.loads(_overrides_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def builtin_settings(voice: str) -> VoiceSettings:
    try:
        return VoiceSettings(**builtin_overrides().get(voice, {}))
    except ValidationError:
        return VoiceSettings()


def set_builtin_settings(voice: str, patch: dict | None) -> VoiceSettings:
    """patch=None — сбросить к значениям по умолчанию."""
    with _lock:
        data = builtin_overrides()
        if patch is None:
            data.pop(voice, None)
            result = VoiceSettings()
        else:
            result = merge(data.get(voice), patch)
            data[voice] = result.model_dump()
        _write_json(_overrides_path(), data)
    return result


# --- Свои голоса -----------------------------------------------------------


def _write_json(path, data) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def _folder(profile_id: str):
    if not store.valid_id(profile_id):
        raise KeyError(profile_id)
    return settings.voices_dir / profile_id


def read_profile(profile_id: str) -> dict:
    folder = _folder(profile_id)
    try:
        profile = json.loads((folder / "profile.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise KeyError(profile_id) from exc
    # Профили версии 0.1 без вида и настроек.
    profile.setdefault("kind", "clone")
    profile.setdefault("settings", VoiceSettings().model_dump())
    profile.setdefault("updated_at", profile.get("created_at", ""))
    if profile["kind"] == "clone" and "reference" not in profile:
        profile["reference"] = _analyze_file(folder / "reference.wav")
        _write_json(folder / "profile.json", profile)
    return profile


def list_profiles() -> list[dict]:
    profiles = []
    for folder in sorted(settings.voices_dir.iterdir()):
        if folder.is_dir() and store.valid_id(folder.name):
            try:
                profiles.append(read_profile(folder.name))
            except KeyError:
                continue
    profiles.sort(key=lambda p: p.get("created_at", ""), reverse=True)
    return profiles


def _check_limit() -> None:
    if len(list(settings.voices_dir.iterdir())) >= MAX_PROFILES:
        raise ValueError(f"Своих голосов не больше {MAX_PROFILES}.")


def _check_name(name: str) -> str:
    name = re.sub(r"\s+", " ", name or "").strip()
    if not name:
        raise ValueError("Укажите название голоса.")
    return name[:60]


def create_preset(name: str, base_voice: str, patch: dict | None, builtin_ids: list[str]) -> dict:
    if base_voice not in builtin_ids:
        raise ValueError(f"Основа пресета — встроенный голос: {', '.join(builtin_ids)}.")
    _check_limit()
    profile_id = uuid.uuid4().hex[:12]
    now = store.now()
    profile = {
        "id": profile_id,
        "name": _check_name(name),
        "kind": "preset",
        "created_at": now,
        "updated_at": now,
        "settings": merge(None, {**(patch or {}), "base_voice": base_voice}).model_dump(),
    }
    with _lock:
        folder = _folder(profile_id)
        folder.mkdir(parents=True)
        _write_json(folder / "profile.json", profile)
    return profile


def decode(raw: bytes) -> tuple[np.ndarray, int]:
    """Прочитать запись и свести к моно float32."""
    import soundfile as sf

    if len(raw) > REFERENCE_MAX_BYTES:
        raise ValueError("Файл больше 30 МБ. Сократите запись.")
    try:
        data, rate = sf.read(io.BytesIO(raw), dtype="float32", always_2d=True)
    except Exception as exc:  # noqa: BLE001 — файл от пользователя
        raise ValueError(
            "Не удалось прочитать аудио. Подходят WAV, FLAC, OGG, MP3."
        ) from exc
    mono = data.mean(axis=1)
    if len(mono) / float(rate) > REFERENCE_MAX_SEC:
        raise ValueError(f"Запись длиннее {REFERENCE_MAX_SEC:.0f} с. Нужно от 3 до 90 секунд.")
    return mono.astype(np.float32), int(rate)


def analyze(raw: bytes, clean: bool = True) -> dict:
    """Отчёт о записи: качество до и после очистки."""
    mono, rate = decode(raw)
    report = audio.analyze_recording(mono, rate)
    if clean:
        report["cleaned"] = audio.analyze_recording(audio.clean_recording(mono, rate), rate)
    return report


def _analyze_file(path) -> dict:
    mono, rate = voice_match.read_mono(path)
    return {
        "duration_sec": round(len(mono) / rate, 2),
        "sample_rate": rate,
        "f0": round(voice_match.median_f0(mono, rate), 1),
        "bands": [round(b, 2) for b in voice_match.band_levels(mono, rate).tolist()],
        "quality": audio.analyze_recording(mono, rate),
    }


def _store_reference(folder, raw: bytes, clean: bool) -> dict:
    import soundfile as sf

    mono, rate = decode(raw)
    if clean:
        mono = audio.clean_recording(mono, rate)
    quality = audio.analyze_recording(mono, rate)
    if quality["speech_sec"] < REFERENCE_MIN_SPEECH_SEC:
        raise ValueError(
            "В записи меньше 3 секунд речи. Нужно от 3 до 90 секунд чистой речи."
        )
    sf.write(str(folder / "reference.tmp.wav"), mono, rate, subtype="PCM_16")
    (folder / "reference.tmp.wav").replace(folder / "reference.wav")
    return _analyze_file(folder / "reference.wav")


def create_clone(
    *,
    name: str,
    consent_by: str,
    consent_confirmed: bool,
    raw: bytes,
    patch: dict | None = None,
    clean: bool = True,
) -> dict:
    """Свой голос из записи. Без согласия не создаётся (ADR-0007)."""
    consent_by = (consent_by or "").strip()
    if not consent_confirmed or not consent_by:
        raise ConsentError(
            "Нужно согласие владельца голоса: отметьте подтверждение и укажите, "
            "кто дал согласие."
        )
    name = _check_name(name)
    _check_limit()
    voice_settings = merge(None, patch)
    profile_id = uuid.uuid4().hex[:12]
    folder = _folder(profile_id)
    folder.mkdir(parents=True)
    try:
        reference = _store_reference(folder, raw, clean)
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    now = store.now()
    profile = {
        "id": profile_id,
        "name": name,
        "kind": "clone",
        "created_at": now,
        "updated_at": now,
        "duration_sec": reference["duration_sec"],
        "consent": {"confirmed": True, "by": consent_by[:120], "at": now},
        "reference": reference,
        "settings": voice_settings.model_dump(),
    }
    _write_json(folder / "profile.json", profile)
    store.journal_add(
        "profile_created", voice_id=profile_id, name=name, consent_by=profile["consent"]["by"]
    )
    return profile


def update_profile(profile_id: str, *, name: str | None, patch: dict | None, builtin_ids) -> dict:
    with _lock:
        profile = read_profile(profile_id)
        if name is not None:
            profile["name"] = _check_name(name)
        if patch is not None:
            merged = merge(profile.get("settings"), patch)
            if profile["kind"] == "preset" and merged.base_voice not in builtin_ids:
                raise ValueError("Основа пресета — встроенный голос.")
            if merged.base_voice not in ("auto", *builtin_ids):
                raise ValueError(f"Неизвестная основа «{merged.base_voice}».")
            profile["settings"] = merged.model_dump()
        profile["updated_at"] = store.now()
        _write_json(_folder(profile_id) / "profile.json", profile)
    if profile["kind"] == "clone":
        store.journal_add("profile_updated", voice_id=profile_id, name=profile["name"])
    return profile


def replace_reference(profile_id: str, raw: bytes, clean: bool = True) -> dict:
    profile = read_profile(profile_id)
    if profile["kind"] != "clone":
        raise ValueError("Запись есть только у своего голоса из записи.")
    profile["reference"] = _store_reference(_folder(profile_id), raw, clean)
    profile["duration_sec"] = profile["reference"]["duration_sec"]
    profile["updated_at"] = store.now()
    _write_json(_folder(profile_id) / "profile.json", profile)
    store.journal_add("reference_replaced", voice_id=profile_id, name=profile["name"])
    return profile


def require_consent(profile: dict) -> None:
    consent = profile.get("consent") or {}
    if profile.get("kind") == "clone" and (not consent.get("confirmed") or not consent.get("by")):
        raise ConsentError("У голоса нет записи о согласии. Синтез этим голосом запрещён.")


def delete_profile(profile_id: str) -> bool:
    try:
        profile = read_profile(profile_id)
    except KeyError:
        return False
    with _lock:
        shutil.rmtree(_folder(profile_id), ignore_errors=True)
    if profile["kind"] == "clone":
        store.journal_add("profile_deleted", voice_id=profile_id, name=profile["name"])
    return True


def public(profile: dict) -> dict:
    """Профиль для ответа API: без внутренних полей записи."""
    out = {k: v for k, v in profile.items() if k != "reference"}
    if "reference" in profile:
        ref = profile["reference"]
        out["reference"] = {
            "duration_sec": ref.get("duration_sec"),
            "f0_hz": ref.get("f0"),
            "quality": ref.get("quality"),
        }
    return out


def license_of(voice: str) -> tuple[str, bool]:
    from . import engines

    if not voice or voice == "auto":
        return "", True
    return engines.license_of(engines.engine_of_voice(voice), voice)
