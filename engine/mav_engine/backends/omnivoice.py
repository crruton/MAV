"""OmniVoice (ADR-0017).

600+ языков, клонирование по записи. Веса CC BY-NC 4.0: только личное
использование. Документация обещает GPU; на CPU не проверено.
"""

from __future__ import annotations

import logging
import threading

from ._optional import CatalogBackend, as_float32, plain, torch_device, torch_dtype

log = logging.getLogger("mav_engine.backends.omnivoice")

MODEL_ID = "k2-fsa/OmniVoice"
SAMPLE_RATE = 24000


class OmniVoiceBackend(CatalogBackend):
    engine = "omnivoice"
    name = "omnivoice"
    sample_rate_hz = SAMPLE_RATE
    supports_cloning = True
    cloning_method = "reference-clone"
    needs_reference = True

    _model = None
    _lock = threading.Lock()

    def _probe(self) -> None:
        import omnivoice  # noqa: F401
        import torch  # noqa: F401

    def _model_instance(self):
        with self._lock:
            if self._model is None:
                from omnivoice import OmniVoice

                device, dtype_name = torch_device()
                log.info("Загрузка %s на %s (%s)", MODEL_ID, device, dtype_name)
                self._model = OmniVoice.from_pretrained(
                    MODEL_ID,
                    device_map=device,
                    dtype=torch_dtype(dtype_name),
                )
            return self._model

    def preload(self, voice: str) -> None:
        self._model_instance()

    def _speak(self, text, voice, speed, expressiveness, rhythm, reference, reference_text):
        model = self._model_instance()
        audio = model.generate(
            text=plain(text),
            ref_audio=reference,
            ref_text=(reference_text or "").strip(),
        )
        return as_float32(audio[0] if isinstance(audio, (list, tuple)) else audio, SAMPLE_RATE)
