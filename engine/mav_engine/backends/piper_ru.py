"""Бэкенд piper-ru: русский синтез на CPU без torch.

Модели: голоса Piper (VITS) для ru_RU, запуск через sherpa-onnx.
Замер на 4 ядрах, 2 потока: RTF 0.07, память процесса 230–300 МБ (ADR-0010).
Частота дискретизации 22,05 кГц.

Ограничение: ударения расставляет встроенный словарь espeak-ng. Пометки
ударений из RUAccent модель не понимает, поэтому они убираются. Омографы
(за́мок / замо́к) читаются одним способом.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path

import numpy as np

from .. import models, voice_match
from ..config import settings
from .base import BaseBackend, Voice

log = logging.getLogger("mav_engine.piper")

PAUSE_SEC = 0.18
# Фраза для измерения тона встроенного голоса. Только звонкие согласные.
CALIBRATION = "Мама мыла раму. Море волнуется раз, море волнуется два."


class PiperRuBackend(BaseBackend):
    name = "piper-ru"
    # Подстройка тона и окраски под запись, не нейросетевой клон.
    supports_cloning = True
    cloning_method = "voice-match"

    def __init__(self) -> None:
        self._engines: dict[str, object] = {}
        self._lock = threading.Lock()
        self._import_error: str | None = None

    def ready(self) -> bool:
        try:
            import sherpa_onnx  # noqa: F401
        except Exception as exc:  # noqa: BLE001
            self._import_error = str(exc)
            return False
        return True

    def install_hint(self) -> str:
        hint = "Установите движок заново: не найден пакет sherpa-onnx."
        return f"{hint} Ошибка: {self._import_error}" if self._import_error else hint

    def voices(self) -> list[Voice]:
        return [
            Voice(spec.voice, spec.name, spec.gender, spec.description)
            for spec in models.CATALOG.values()
        ]

    # --- модель ------------------------------------------------------------

    def _engine(self, voice: str):
        if voice not in models.CATALOG:
            raise ValueError(
                f"Неизвестный голос «{voice}». Доступны: {', '.join(models.CATALOG)}"
            )
        if voice in self._engines:
            return self._engines[voice]
        folder = models.model_dir(voice)
        if folder is None:
            raise models.ModelMissing(voice)

        import sherpa_onnx

        spec = models.CATALOG[voice]
        config = sherpa_onnx.OfflineTtsConfig(
            model=sherpa_onnx.OfflineTtsModelConfig(
                vits=sherpa_onnx.OfflineTtsVitsModelConfig(
                    model=str(folder / spec.onnx),
                    tokens=str(folder / "tokens.txt"),
                    data_dir=str(folder / "espeak-ng-data"),
                ),
                num_threads=min(4, os.cpu_count() or 2),
                provider="cpu",
            ),
        )
        log.info("Загрузка модели голоса %s", voice)
        self._engines[voice] = sherpa_onnx.OfflineTts(config)
        return self._engines[voice]

    def _speak(self, voice: str, text: str, speed: float) -> tuple[np.ndarray, int]:
        engine = self._engine(voice)
        # Модель читает знак «+» как слово «плюс».
        result = engine.generate(text.replace("+", ""), sid=0, speed=speed)
        return np.asarray(result.samples, dtype=np.float32), int(result.sample_rate)

    def _base_f0(self, voice: str) -> float:
        """Основной тон встроенного голоса. Измеряется один раз, хранится на диске."""
        cache = settings.model_dir / "voice-f0.json"
        try:
            known = json.loads(cache.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            known = {}
        if voice not in known:
            audio, rate = self._speak(voice, CALIBRATION, 1.0)
            known[voice] = voice_match.median_f0(audio, rate)
            try:
                cache.write_text(json.dumps(known), encoding="utf-8")
            except OSError:
                pass
        return float(known[voice])

    # --- синтез ------------------------------------------------------------

    def synth(
        self,
        segments: list[str],
        voice: str,
        speed: float = 1.0,
        reference: Path | None = None,
    ) -> tuple[np.ndarray, int]:
        with self._lock:
            ratio, bands = 1.0, None
            if reference is not None:
                # Основа — любой скачанный голос, включая женский: так запись
                # женского голоса не упирается в предел сдвига тона.
                installed = [v for v in models.CATALOG if models.model_dir(v)]
                if not installed:
                    raise models.ModelMissing(models.DEFAULT_VOICE)
                target = voice_match.analyze(reference)
                bases = {v: self._base_f0(v) for v in installed}
                voice = voice_match.pick_base(target["f0"], bases)
                ratio = voice_match.pitch_ratio(target["f0"], bases[voice])
                bands = target["bands"]

            chunks: list[np.ndarray] = []
            rate = 22050
            for segment in segments:
                # Пересчёт по частоте сожмёт речь в ratio раз: синтезируем длиннее.
                audio, rate = self._speak(voice, segment, speed / ratio)
                if not len(audio):
                    continue
                chunks.append(voice_match.resample(audio, ratio))
                chunks.append(np.zeros(int(rate * PAUSE_SEC), dtype=np.float32))

            if not chunks:
                return np.zeros(0, dtype=np.float32), rate
            audio = np.concatenate(chunks).astype(np.float32)
            if bands is not None:
                audio = voice_match.equalize(audio, rate, bands)
            return audio, rate
