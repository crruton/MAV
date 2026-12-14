"""Qwen3-TTS 0.6B CustomVoice (ADR-0016).

Русский язык задаётся отдельным аргументом, поэтому голоса — пресеты спикера.
Первый синтез скачивает веса в HF_HOME (~/.mav/hf). На CPU работает, но
медленно; на GPU заметно быстрее.
"""

from __future__ import annotations

import logging
import threading

from ._optional import CatalogBackend, as_float32, plain, torch_device, torch_dtype

log = logging.getLogger("mav_engine.backends.qwen3")

MODEL_ID = "Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice"
LANGUAGE = "Russian"


class Qwen3TTSBackend(CatalogBackend):
    engine = "qwen3-tts"
    name = "qwen3-tts"
    sample_rate_hz = 24000
    supports_cloning = False
    cloning_method = "preset-speakers"

    _model = None
    _lock = threading.Lock()

    def _probe(self) -> None:
        import qwen_tts  # noqa: F401
        import torch  # noqa: F401

    def _model_instance(self):
        with self._lock:
            if self._model is None:
                import torch
                from qwen_tts import Qwen3TTSModel

                device, dtype_name = torch_device()
                log.info("Загрузка %s на %s (%s)", MODEL_ID, device, dtype_name)
                self._model = Qwen3TTSModel.from_pretrained(
                    MODEL_ID,
                    device_map=device,
                    dtype=torch_dtype(dtype_name),
                )
            return self._model

    def preload(self, voice: str) -> None:
        self._model_instance()

    def _speak(self, text, voice, speed, expressiveness, rhythm, reference, reference_text):
        model = self._model_instance()
        wavs, rate = model.generate_custom_voice(
            text=plain(text),
            language=LANGUAGE,
            speaker=voice,
        )
        if not wavs:
            raise RuntimeError("Qwen3-TTS вернул пустой звук.")
        return as_float32(wavs[0], rate)
