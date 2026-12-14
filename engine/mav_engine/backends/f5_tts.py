"""F5-TTS с русским чекпойнтом (ADR-0017).

Веса CC BY-NC 4.0. Нужна запись-образец и её текст. На CPU работает, но
фраза может синтезироваться минутами.
"""

from __future__ import annotations

import logging
import threading

from ._optional import CatalogBackend, as_float32, plain, torch_device

log = logging.getLogger("mav_engine.backends.f5")

REPO = "Misha24-10/F5-TTS_RUSSIAN"
CKPT = "F5TTS_v1_Base/model_240000_inference.safetensors"
VOCAB = "F5TTS_v1_Base/vocab.txt"
SAMPLE_RATE = 24000


class F5Backend(CatalogBackend):
    engine = "f5-tts"
    name = "f5-tts"
    sample_rate_hz = SAMPLE_RATE
    supports_cloning = True
    cloning_method = "reference-clone"
    needs_reference = True

    _model = None
    _lock = threading.Lock()

    def _probe(self) -> None:
        import f5_tts  # noqa: F401
        import torch  # noqa: F401

    def _model_instance(self):
        with self._lock:
            if self._model is None:
                from f5_tts.api import F5TTS
                from huggingface_hub import hf_hub_download

                device, _ = torch_device()
                log.info("Загрузка F5-TTS %s на %s", REPO, device)
                self._model = F5TTS(
                    model="F5TTS_v1_Base",
                    ckpt_file=hf_hub_download(REPO, CKPT),
                    vocab_file=hf_hub_download(REPO, VOCAB),
                    device=device,
                )
            return self._model

    def preload(self, voice: str) -> None:
        self._model_instance()

    def _speak(self, text, voice, speed, expressiveness, rhythm, reference, reference_text):
        model = self._model_instance()
        wav, rate, _ = model.infer(
            ref_file=reference,
            ref_text=(reference_text or "").strip(),
            gen_text=plain(text),
            nfe_step=32,
            cfg_strength=2.0,
            speed=float(max(0.25, min(4.0, speed))),
        )
        return as_float32(wav, rate or SAMPLE_RATE)
