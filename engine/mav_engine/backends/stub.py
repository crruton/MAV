"""Заглушка синтеза: тон вместо речи.

Нужна, чтобы проверять весь путь сервиса без моделей: тесты, CI, сборка.
Высота тона: «Света» 220 Гц, «Дима» 140 Гц. Темп и длина фрагмента
меняют длительность.
"""

from __future__ import annotations

import re

import numpy as np

from .base import BaseBackend, Voice

SAMPLE_RATE = 24000
_FREQ = {"sveta": 220.0, "dima": 140.0}


class StubBackend(BaseBackend):
    name = "stub"
    engine = "stub"

    def ready(self) -> bool:
        return True

    def install_hint(self) -> str:
        return "Заглушка всегда готова."

    def voices(self) -> list[Voice]:
        return [
            Voice("sveta", "Света (заглушка)", "female", "Тон 220 Гц"),
            Voice("dima", "Дима (заглушка)", "male", "Тон 140 Гц"),
        ]

    def sample_rate(self, voice):
        return SAMPLE_RATE

    def speak(
        self, text, voice, speed=1.0, expressiveness=None, rhythm=None,
        reference=None, reference_text=None,
    ):
        if voice not in _FREQ:
            raise ValueError(f"Неизвестный голос «{voice}». Доступны: {', '.join(_FREQ)}")
        letters = len(re.sub(r"\[\[.*?\]\]|[\ś]", "x", text))
        if not letters:
            return np.zeros(0, dtype=np.float32), SAMPLE_RATE
        # 0.06 с на символ — примерно темп речи.
        duration = max(0.25, letters * 0.06 / max(speed, 0.1))
        t = np.arange(int(SAMPLE_RATE * duration), dtype=np.float32) / SAMPLE_RATE
        wave = 0.3 * np.sin(2 * np.pi * _FREQ[voice] * t)
        fade = min(int(SAMPLE_RATE * 0.02), len(wave) // 4)
        if fade:
            ramp = np.linspace(0.0, 1.0, fade, dtype=np.float32)
            wave[:fade] *= ramp
            wave[-fade:] *= ramp[::-1]
        return wave.astype(np.float32), SAMPLE_RATE

    def phonemize(self, text, voice):
        return [text]
