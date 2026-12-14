"""OGG TTS 0.75B (ADR-0017).

Клонируется из FashionFlora/ogg-tts: PyPI-пакета нет. Веса под Fish Audio
Community License (research use), поэтому нужно согласие и только личное
использование. Пример в карточке модели рассчитан на CUDA.
"""

from __future__ import annotations

import logging
import os
import sys
import threading
from pathlib import Path

from ._optional import CatalogBackend, as_float32, plain

log = logging.getLogger("mav_engine.backends.ogg")

REPO_URL = "https://github.com/FashionFlora/ogg-tts"
MODEL_REPO = "FashionFlora/ogg-tts"
SAMPLE_RATE = 44100


def root() -> Path:
    explicit = os.environ.get("MAV_OGG_DIR")
    return Path(explicit) if explicit else Path.home() / ".mav" / "engines" / "ogg-tts"


class OggBackend(CatalogBackend):
    engine = "ogg-tts"
    name = "ogg-tts"
    sample_rate_hz = SAMPLE_RATE
    supports_cloning = True
    cloning_method = "reference-clone"
    needs_reference = True

    _model = None
    _codec = None
    _lock = threading.Lock()

    def _probe(self) -> None:
        base = root()
        if not base.is_dir():
            raise RuntimeError(
                f"Нет репозитория ogg-tts в {base}. Установите вручную: {REPO_URL}"
            )
        import torch

        if not torch.cuda.is_available():
            raise RuntimeError("OGG TTS в примерах требует CUDA. Нужен GPU.")
        if str(base) not in sys.path:
            sys.path.insert(0, str(base))
        import infer_omnifish  # noqa: F401
        import fish_codec  # noqa: F401

    def _load(self):
        with self._lock:
            if self._model is None:
                base = root()
                if str(base) not in sys.path:
                    sys.path.insert(0, str(base))
                from huggingface_hub import hf_hub_download

                import fish_codec as fc
                import infer_omnifish as inf

                log.info("Загрузка OGG TTS из %s", MODEL_REPO)
                self._model = inf.load_model(
                    hf_hub_download(MODEL_REPO, "model.safetensors"), "cuda"
                )
                self._codec = fc.load_codec("cuda")
            return self._model, self._codec

    def preload(self, voice: str) -> None:
        self._load()

    def _speak(self, text, voice, speed, expressiveness, rhythm, reference, reference_text):
        import fish_codec as fc
        import infer_omnifish as inf

        model, codec = self._load()
        codes = inf.generate_cached(model, None, reference, reference_text or "", plain(text), "ru", cfg=1.5)
        audio = fc.decode(codec, codes[None].cuda())[0].float().cpu().numpy()
        return as_float32(audio, SAMPLE_RATE)
