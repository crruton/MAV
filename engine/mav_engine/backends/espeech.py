"""ESpeech-TTS 1 RL-V2 — русский файнтюн F5-TTS (ADR-0016).

Отдельного пакета нет: чекпойнт и скрипт живут на Hugging Face, движок —
`f5-tts`. Веса Apache-2.0, поэтому движок разрешён для коммерции.
"""

from __future__ import annotations

import logging
import threading

from ._optional import CatalogBackend, as_float32, plain

log = logging.getLogger("mav_engine.backends.espeech")

REPO = "ESpeech/ESpeech-TTS-1_RL-V2"
CKPT = "espeech_tts_rlv2.pt"
VOCAB = "vocab.txt"
SAMPLE_RATE = 24000
CFG = dict(dim=1024, depth=22, heads=16, ff_mult=2, text_dim=512, conv_layers=4)


class ESpeechBackend(CatalogBackend):
    engine = "espeech"
    name = "espeech"
    sample_rate_hz = SAMPLE_RATE
    supports_cloning = True
    cloning_method = "reference-clone"
    needs_reference = True

    _model = None
    _vocoder = None
    _lock = threading.Lock()

    def _probe(self) -> None:
        import f5_tts  # noqa: F401
        import torch  # noqa: F401

    def _load(self):
        with self._lock:
            if self._model is None:
                from f5_tts.infer.utils_infer import load_model, load_vocoder
                from f5_tts.model import DiT
                from huggingface_hub import hf_hub_download

                log.info("Загрузка ESpeech-TTS %s", REPO)
                self._model = load_model(
                    DiT,
                    CFG,
                    hf_hub_download(REPO, CKPT),
                    vocab_file=hf_hub_download(REPO, VOCAB),
                )
                self._vocoder = load_vocoder()
            return self._model, self._vocoder

    def preload(self, voice: str) -> None:
        self._load()

    def _speak(self, text, voice, speed, expressiveness, rhythm, reference, reference_text):
        from f5_tts.infer.utils_infer import infer_process, preprocess_ref_audio_text

        model, vocoder = self._load()
        ref, ref_text = preprocess_ref_audio_text(reference, (reference_text or "").strip())
        wav, rate, _ = infer_process(ref, ref_text, plain(text), model, vocoder)
        return as_float32(wav, rate or SAMPLE_RATE)
