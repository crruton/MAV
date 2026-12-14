"""Silero TTS v5.6, русские голоса (ADR-0017).

Веса CC BY-NC 4.0: только личное использование, нужно согласие пользователя.
Работает на CPU без GPU, около 145 МБ весов.
"""

from __future__ import annotations

import logging
import re
import threading

from ._optional import CatalogBackend, as_float32

log = logging.getLogger("mav_engine.backends.silero")

MODEL = "v5_6_ru"
SAMPLE_RATE = 48000
ACCENTED = re.compile(r"([аеёиоуыэюяАЕЁИОУЫЭЮЯ])\u0301")


def silero_text(text: str) -> str:
    """Ударение U+0301 Silero понимает как «+» перед гласной."""
    text = ACCENTED.sub(r"+\1", text)
    return re.sub(r"\s+", " ", text.replace("\u0301", "")).strip()


class SileroBackend(CatalogBackend):
    engine = "silero"
    name = "silero"
    sample_rate_hz = SAMPLE_RATE
    supports_cloning = False
    cloning_method = "preset-speakers"

    _model = None
    _lock = threading.Lock()

    def _probe(self) -> None:
        import torch  # noqa: F401
        import silero  # noqa: F401

    def _model_instance(self):
        with self._lock:
            if self._model is None:
                from silero import silero_tts

                log.info("Загрузка Silero %s", MODEL)
                model, _ = silero_tts(language="ru", speaker=MODEL)
                self._model = model
            return self._model

    def preload(self, voice: str) -> None:
        self._model_instance()

    def _speak(self, text, voice, speed, expressiveness, rhythm, reference, reference_text):
        model = self._model_instance()
        sound = model.apply_tts(
            text=silero_text(text),
            speaker=voice,
            sample_rate=SAMPLE_RATE,
        )
        return as_float32(sound, SAMPLE_RATE)
