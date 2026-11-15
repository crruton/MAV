"""Бэкенд kokoro-ru: русский синтез на CPU.

Модель: zaakirio/kokoro-ru, 82M параметров, лицензия openrail.
Три голоса: sveta, masha (женские), dima (мужской).
Частота дискретизации 24 кГц.

Требует пакеты torch, kokoro, huggingface-hub. Если их нет — ready() = False,
и движок сообщает, что установить.

ВАЖНО: на машине разработчика этот бэкенд не проверялся (нет torch).
Проверка — этап 0 дорожной карты.
"""

from __future__ import annotations

import logging
import threading

import numpy as np

from ..config import settings
from .base import BaseBackend, Voice

log = logging.getLogger("mav_engine.kokoro")

REPO_ID = "zaakirio/kokoro-ru"
SAMPLE_RATE = 24000

# Файл чекпоинта на голос. sveta и masha делят один чекпоинт.
_VOICE_FILES = {
    "sveta": ("kokoro-ru-v2-base.pth", "voices/sveta.pt"),
    "masha": ("kokoro-ru-v2-base.pth", "voices/masha.pt"),
    "dima": ("kokoro-ru-v2-dima.pth", "voices/dima.pt"),
}

_VOICES = [
    Voice("sveta", "Света", "female", "Флагманский голос, женский"),
    Voice("masha", "Маша", "female", "Женский, ровнее по тембру"),
    Voice("dima", "Дима", "male", "Мужской, ярче по тембру"),
]


class KokoroRuBackend(BaseBackend):
    name = "kokoro-ru"

    def __init__(self) -> None:
        self._models: dict[str, object] = {}
        self._packs: dict[str, object] = {}
        self._g2p = None
        self._lock = threading.Lock()
        self._import_error: str | None = None

    # --- готовность ---------------------------------------------------------

    def _imports(self):
        """Импорт тяжёлых зависимостей. Кэшируется."""
        try:
            import torch
            from huggingface_hub import hf_hub_download
            from kokoro import KModel

            return torch, hf_hub_download, KModel
        except Exception as exc:  # noqa: BLE001
            self._import_error = str(exc)
            return None

    def ready(self) -> bool:
        return self._imports() is not None

    def install_hint(self) -> str:
        hint = (
            "Установите зависимости синтеза: "
            "pip install -e engine[kokoro]. "
            "Нужны torch, kokoro, huggingface-hub."
        )
        if self._import_error:
            hint += f" Ошибка импорта: {self._import_error}"
        return hint

    # --- голоса -------------------------------------------------------------

    def voices(self) -> list[Voice]:
        return list(_VOICES)

    # --- загрузка модели ----------------------------------------------------

    def _load_voice(self, voice: str):
        """Загрузить чекпоинт и voicepack. Кэш в памяти."""
        if voice not in _VOICE_FILES:
            raise ValueError(
                f"Неизвестный голос «{voice}». Доступны: {', '.join(_VOICE_FILES)}"
            )

        with self._lock:
            if voice in self._packs:
                return self._models[voice], self._packs[voice]

            imports = self._imports()
            if imports is None:
                raise RuntimeError(self.install_hint())
            torch, hf_hub_download, KModel = imports

            model_file, pack_file = _VOICE_FILES[voice]

            model_path = hf_hub_download(
                repo_id=REPO_ID,
                filename=model_file,
                cache_dir=str(settings.model_dir),
            )
            pack_path = hf_hub_download(
                repo_id=REPO_ID,
                filename=pack_file,
                cache_dir=str(settings.model_dir),
            )

            log.info("Загрузка модели %s для голоса %s", model_file, voice)
            model = KModel(repo_id=REPO_ID, model=model_path).eval()
            pack = torch.load(pack_path, map_location="cpu", weights_only=False)

            self._models[voice] = model
            self._packs[voice] = pack
            return model, pack

    def _load_g2p(self):
        """Русский G2P из репозитория модели: текст → IPA с ударениями."""
        if self._g2p is not None:
            return self._g2p

        with self._lock:
            if self._g2p is not None:
                return self._g2p

            from huggingface_hub import hf_hub_download

            path = hf_hub_download(
                repo_id=REPO_ID,
                filename="ru_g2p.py",
                cache_dir=str(settings.model_dir),
            )
            # Модуль лежит рядом с весами, импортируем по пути.
            import importlib.util

            spec = importlib.util.spec_from_file_location("mav_ru_g2p", path)
            if spec is None or spec.loader is None:
                raise RuntimeError("Не удалось загрузить ru_g2p.py")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)

            self._g2p = module.RuG2P()
            return self._g2p

    # --- синтез -------------------------------------------------------------

    def synth(
        self,
        segments: list[str],
        voice: str,
        speed: float = 1.0,
        reference=None,
    ) -> tuple[np.ndarray, int]:
        if reference is not None:
            raise NotImplementedError("Бэкенд kokoro-ru не умеет клонировать голос.")
        imports = self._imports()
        if imports is None:
            raise RuntimeError(self.install_hint())
        torch, _, _ = imports

        model, pack = self._load_voice(voice)
        g2p = self._load_g2p()

        chunks: list[np.ndarray] = []
        for segment in segments:
            # G2P принимает текст, а не IPA. Ударения «+» он понимает.
            ipa, _oov = g2p(segment)
            if not ipa:
                continue

            with torch.no_grad():
                result = model(
                    ipa,
                    pack[len(ipa) - 1],
                    speed,
                    return_output=True,
                )
            audio = result.audio.cpu().numpy().astype(np.float32)
            chunks.append(audio)
            # Пауза между предложениями.
            chunks.append(np.zeros(int(SAMPLE_RATE * 0.15), dtype=np.float32))

        if not chunks:
            return np.zeros(0, dtype=np.float32), SAMPLE_RATE

        return np.concatenate(chunks).astype(np.float32), SAMPLE_RATE
