"""Общая обвязка необязательных движков.

Каждый тяжёлый движок объявляет `engine` и реализует `_probe()` (есть ли
библиотека) и `_speak()`. Всё остальное — каталог, лицензия, голоса, подсказки
— берётся отсюда, чтобы не дублировать код в десяти файлах (ADR-0016).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from .. import engines
from .base import BaseBackend, Voice


class CatalogBackend(BaseBackend):
    engine: str = ""
    sample_rate_hz: int = 24000
    # Голоса, для которых нужна запись-образец.
    needs_reference: bool = False

    def __init__(self) -> None:
        self._error: str | None = None

    @property
    def spec(self):
        return engines.CATALOG[self.engine]

    def ready(self) -> bool:
        try:
            self._probe()
        except Exception as exc:  # noqa: BLE001 — нет пакета, нет весов, нет GPU
            self._error = str(exc)
            return False
        return True

    def _probe(self) -> None:
        raise NotImplementedError

    def install_hint(self) -> str:
        hint = engines.install_hint(self.engine)
        return f"{hint} Ошибка: {self._error}" if self._error else hint

    def voices(self) -> list[Voice]:
        return [
            Voice(
                engines.voice_id(self.engine, v.id),
                v.name,
                v.gender,
                v.description,
                self.engine,
            )
            for v in self.spec.voices
        ]

    def installed(self, voice: str) -> bool:
        # Веса тяжёлых моделей скачиваются при первом синтезе. Считаем голос
        # доступным, если установлена библиотека.
        return self.ready()

    def sample_rate(self, voice: str) -> int:
        return self.sample_rate_hz

    def speak(
        self,
        text: str,
        voice: str,
        speed: float = 1.0,
        expressiveness: float | None = None,
        rhythm: float | None = None,
        reference: str | None = None,
        reference_text: str | None = None,
    ) -> tuple[np.ndarray, int]:
        if not self.ready():
            raise engines.EngineNotReady(self.engine, self._error or "")
        engines.require_consent(self.engine)
        native = engines.native_voice(voice)
        if self.needs_reference and not reference:
            raise ValueError(
                f"Движку «{self.spec.title}» нужна запись-образец. Создайте свой голос "
                "из записи и выберите его."
            )
        if reference and not Path(reference).is_file():
            raise ValueError("Запись-образец не найдена.")
        return self._speak(
            text, native, speed, expressiveness, rhythm, reference, reference_text
        )

    def _speak(
        self,
        text: str,
        voice: str,
        speed: float,
        expressiveness: float | None,
        rhythm: float | None,
        reference: str | None,
        reference_text: str | None,
    ) -> tuple[np.ndarray, int]:
        raise NotImplementedError


def as_float32(sound, rate: int) -> tuple[np.ndarray, int]:
    """Привести ответ модели к моно float32."""
    array = np.asarray(sound, dtype=np.float32)
    if array.ndim > 1:
        array = array.mean(axis=1) if array.shape[0] > array.shape[1] else array.mean(axis=0)
    peak = float(np.max(np.abs(array))) if array.size else 0.0
    if peak > 1.0:
        array = array / peak
    return array.reshape(-1), int(rate)


def plain(text: str) -> str:
    """Текст без разметки MAV: знака ударения и фонем.

    Тяжёлые модели не понимают U+0301 и `[[…]]`, у них свои ударения.
    """
    import re

    text = text.replace("\u0301", "")
    text = re.sub(r"\[\[(.+?)\]\]", r"\1", text)
    return re.sub(r"\s+", " ", text).strip()


def torch_device() -> tuple[str, str]:
    """Устройство и dtype для torch-моделей: CUDA, если есть, иначе CPU."""
    import torch

    if torch.cuda.is_available():
        return "cuda:0", "bfloat16"
    return "cpu", "float32"


def torch_dtype(name: str):
    import torch

    return getattr(torch, name)


def device_map() -> str:
    """Строка для `from_pretrained(device_map=...)`."""
    return torch_device()[0]
