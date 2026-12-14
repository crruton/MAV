"""Chatterbox Multilingual V3 (ADR-0016).

23 языка, русский `ru`, клонирование по записи и эмоции. Код и веса MIT.
На CPU работает, но медленно.
"""

from __future__ import annotations

import logging
import threading

from ._optional import CatalogBackend, as_float32, plain, torch_device

log = logging.getLogger("mav_engine.backends.chatterbox")

LANGUAGE = "ru"
SAMPLE_RATE = 24000


class ChatterboxBackend(CatalogBackend):
    engine = "chatterbox"
    name = "chatterbox"
    sample_rate_hz = SAMPLE_RATE
    supports_cloning = True
    cloning_method = "reference-clone"
    needs_reference = True

    _model = None
    _lock = threading.Lock()

    def _probe(self) -> None:
        import chatterbox  # noqa: F401
        import torch  # noqa: F401

    def _model_instance(self):
        with self._lock:
            if self._model is None:
                from chatterbox.mtl_tts import ChatterboxMultilingualTTS

                device, _ = torch_device()
                log.info("Загрузка Chatterbox V3 на %s", device)
                self._model = ChatterboxMultilingualTTS.from_pretrained(
                    device=device, t3_model="v3"
                )
            return self._model

    def preload(self, voice: str) -> None:
        self._model_instance()

    def _speak(self, text, voice, speed, expressiveness, rhythm, reference, reference_text):
        model = self._model_instance()
        wav = model.generate(
            plain(text),
            language_id=LANGUAGE,
            audio_prompt_path=reference,
        )
        if hasattr(wav, "detach"):
            wav = wav.detach().cpu().float().numpy()
        return as_float32(wav, getattr(model, "sr", SAMPLE_RATE))
