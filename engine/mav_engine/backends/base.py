"""Интерфейс бэкенда синтеза.

Бэкенд умеет одно: произнести фрагмент текста одним голосом с заданным темпом
и параметрами модели. Высоту, тембр, паузы, громкость и формат делает
`synthesis.py` одинаково для всех бэкендов (ADR-0012).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Voice:
    id: str
    name: str
    gender: str
    description: str = ""
    engine: str = ""


class BaseBackend(ABC):
    name: str = "base"
    # id движка в каталоге engines.py. У piper — piper-ru.
    engine: str = "base"
    # Подстройка под запись голоса доступна, если бэкенд может говорить
    # встроенными голосами: тон и тембр подгоняет synthesis.py.
    supports_cloning: bool = True
    cloning_method: str = "voice-match"
    # Нужна ли запись-образец для синтеза (F5, Chatterbox, CosyVoice).
    needs_reference: bool = False
    # Значения параметров модели по умолчанию.
    default_expressiveness: float = 0.667
    default_rhythm: float = 0.8

    @abstractmethod
    def ready(self) -> bool:
        """Готов ли бэкенд к работе. Не должен бросать исключений."""

    @abstractmethod
    def install_hint(self) -> str:
        """Что сделать, чтобы бэкенд стал готов."""

    @abstractmethod
    def voices(self) -> list[Voice]:
        """Встроенные голоса."""

    @abstractmethod
    def sample_rate(self, voice: str) -> int:
        """Частота дискретизации голоса."""

    def installed(self, voice: str) -> bool:
        """Есть ли модель голоса на диске."""
        return True

    def license(self, voice: str) -> tuple[str, bool]:
        """Лицензия весов голоса: текст и разрешена ли коммерция."""
        from .. import engines

        return engines.license_of(self.engine, voice)

    @abstractmethod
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
        """Произнести фрагмент: моно float32 и частота дискретизации.

        В тексте могут быть знак ударения U+0301 и фонемы `[[…]]`.
        `reference` — путь к записи-образцу для движков клонирования.
        """

    def phonemize(self, text: str, voice: str) -> list[str]:
        """Фонемы по предложениям, для показа. Пусто, если бэкенд не умеет."""
        return []

    def preload(self, voice: str) -> None:
        """Загрузить модель заранее."""
