"""Интерфейс бэкенда синтеза."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

import numpy as np


@dataclass(frozen=True)
class Voice:
    id: str
    name: str
    gender: str
    description: str = ""


class BaseBackend(ABC):
    """Базовый класс бэкенда.

    Контракт: synth() возвращает моно-аудио float32 в диапазоне [-1, 1]
    и частоту дискретизации. Склейка сегментов — забота бэкенда.
    """

    name: str = "base"

    @abstractmethod
    def ready(self) -> bool:
        """Готов ли бэкенд к работе. Не должен бросать исключений."""

    @abstractmethod
    def install_hint(self) -> str:
        """Что сделать, чтобы бэкенд стал готов."""

    @abstractmethod
    def voices(self) -> list[Voice]:
        """Список доступных голосов."""

    @abstractmethod
    def synth(
        self,
        segments: list[str],
        voice: str,
        speed: float = 1.0,
    ) -> tuple[np.ndarray, int]:
        """Синтезировать сегменты и вернуть (аудио, sample_rate)."""

    def write_wav(self, path: Path, audio: np.ndarray, sample_rate: int) -> None:
        """Записать WAV. Общая реализация для всех бэкендов."""
        import soundfile as sf

        path.parent.mkdir(parents=True, exist_ok=True)
        sf.write(str(path), audio, sample_rate, subtype="PCM_16")
