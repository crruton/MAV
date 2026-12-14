"""CosyVoice 3 0.5B (ADR-0016).

Ставится только из репозитория FunAudioLLM/CosyVoice: PyPI-пакета нет.
Путь задаётся MAV_COSYVOICE_DIR, по умолчанию ~/.mav/engines/CosyVoice.
Нужна запись-образец и её текст.
"""

from __future__ import annotations

import logging
import os
import sys
import threading
from pathlib import Path

from ._optional import CatalogBackend, as_float32, plain

log = logging.getLogger("mav_engine.backends.cosyvoice")

REPO_URL = "https://github.com/FunAudioLLM/CosyVoice"
MODEL_ID = "Fun-CosyVoice3-0.5B-2512"
SAMPLE_RATE = 24000
PROMPT_PREFIX = "You are a helpful assistant.<|endofprompt|>"


def root() -> Path:
    explicit = os.environ.get("MAV_COSYVOICE_DIR")
    return Path(explicit) if explicit else Path.home() / ".mav" / "engines" / "CosyVoice"


def model_dir(base: Path) -> Path:
    explicit = os.environ.get("MAV_COSYVOICE_MODEL")
    if explicit:
        return Path(explicit)
    candidates = [base / "pretrained_models" / MODEL_ID]
    candidates += sorted((base / "pretrained_models").glob("Fun-CosyVoice3*"))
    for path in candidates:
        if path.is_dir():
            return path
    return candidates[0]


class CosyVoiceBackend(CatalogBackend):
    engine = "cosyvoice3"
    name = "cosyvoice3"
    sample_rate_hz = SAMPLE_RATE
    supports_cloning = True
    cloning_method = "reference-clone"
    needs_reference = True

    _model = None
    _lock = threading.Lock()

    def _probe(self) -> None:
        base = root()
        if not (base / "cosyvoice").is_dir():
            raise RuntimeError(
                f"Нет репозитория CosyVoice в {base}. Установите вручную: {REPO_URL}"
            )
        if not model_dir(base).is_dir():
            raise RuntimeError(f"Нет весов CosyVoice в {model_dir(base)}.")
        for path in (base, base / "third_party" / "Matcha-TTS"):
            if path.is_dir() and str(path) not in sys.path:
                sys.path.insert(0, str(path))
        import torch  # noqa: F401
        from cosyvoice.cli.cosyvoice import AutoModel  # noqa: F401

    def _model_instance(self):
        with self._lock:
            if self._model is None:
                base = root()
                for path in (base, base / "third_party" / "Matcha-TTS"):
                    if path.is_dir() and str(path) not in sys.path:
                        sys.path.insert(0, str(path))
                from cosyvoice.cli.cosyvoice import AutoModel

                log.info("Загрузка CosyVoice из %s", model_dir(base))
                self._model = AutoModel(model_dir=str(model_dir(base)))
            return self._model

    def preload(self, voice: str) -> None:
        self._model_instance()

    def _speak(self, text, voice, speed, expressiveness, rhythm, reference, reference_text):
        model = self._model_instance()
        prompt_text = PROMPT_PREFIX + (reference_text or "").strip()
        parts = []
        for out in model.inference_zero_shot(
            plain(text), prompt_text, reference, stream=False
        ):
            parts.append(as_float32(out["tts_speech"], model.sample_rate)[0])
        if not parts:
            raise RuntimeError("CosyVoice вернул пустой звук.")
        import numpy as np

        return np.concatenate(parts), int(model.sample_rate or SAMPLE_RATE)
