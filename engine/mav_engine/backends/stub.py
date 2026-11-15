"""Заглушка синтеза: генерирует тон вместо речи.

Нужна для двух вещей:
1. Проверить сквозной путь текст → WAV → плеер без скачивания моделей.
2. Тесты не зависят от наличия torch.

Тон модулируется по длине сегмента, чтобы слышать, что сегментация работает.
"""

from __future__ import annotations

import numpy as np

from .base import BaseBackend, Voice

SAMPLE_RATE = 24000


class StubBackend(BaseBackend):
    name = "stub"
    # Заглушка «клонирует» высоту тона референса. Нужна, чтобы проверять
    # путь согласие → профиль → синтез → журнал без модели.
    supports_cloning = True

    def ready(self) -> bool:
        return True

    def install_hint(self) -> str:
        return "Заглушка всегда готова."

    def voices(self) -> list[Voice]:
        return [
            Voice("sveta", "Света (заглушка)", "female", "Тон 220 Гц"),
            Voice("dima", "Дима (заглушка)", "male", "Тон 140 Гц"),
        ]

    def synth(
        self,
        segments: list[str],
        voice: str,
        speed: float = 1.0,
        reference=None,
    ) -> tuple[np.ndarray, int]:
        if reference is not None:
            base_freq = estimate_pitch(reference)
        else:
            base_freq = 220.0 if voice != "dima" else 140.0
        chunks: list[np.ndarray] = []

        for index, segment in enumerate(segments):
            # 0.06 с на символ — примерно темп речи.
            duration = max(0.25, len(segment) * 0.06 / max(speed, 0.1))
            samples = int(SAMPLE_RATE * duration)
            t = np.arange(samples, dtype=np.float32) / SAMPLE_RATE

            # Меняем частоту на каждом сегменте, чтобы слышать границы.
            freq = base_freq * (1.0 + 0.08 * (index % 3))
            wave = 0.18 * np.sin(2 * np.pi * freq * t)

            # Плавные края, чтобы не было щелчков.
            fade = min(int(SAMPLE_RATE * 0.02), samples // 4)
            if fade > 0:
                ramp = np.linspace(0.0, 1.0, fade, dtype=np.float32)
                wave[:fade] *= ramp
                wave[-fade:] *= ramp[::-1]

            chunks.append(wave)
            # Пауза между сегментами.
            chunks.append(np.zeros(int(SAMPLE_RATE * 0.12), dtype=np.float32))

        if not chunks:
            return np.zeros(0, dtype=np.float32), SAMPLE_RATE

        return np.concatenate(chunks).astype(np.float32), SAMPLE_RATE


def estimate_pitch(path) -> float:
    """Оценить основной тон записи автокорреляцией. Диапазон 70–400 Гц."""
    import soundfile as sf

    audio, rate = sf.read(str(path), dtype="float32", always_2d=True)
    mono = audio.mean(axis=1)
    # Берём самый громкий отрезок в 0.2 с: там точно есть голос.
    window = int(rate * 0.2)
    if len(mono) <= window:
        return 180.0
    step = max(1, window // 2)
    starts = range(0, len(mono) - window, step)
    best = max(starts, key=lambda s: float(np.abs(mono[s : s + window]).sum()))
    frame = mono[best : best + window]
    frame = frame - frame.mean()
    if not np.any(frame):
        return 180.0
    corr = np.correlate(frame, frame, mode="full")[window - 1 :]
    low, high = int(rate / 400), int(rate / 70)
    if high >= len(corr) or low >= high:
        return 180.0
    lag = low + int(np.argmax(corr[low:high]))
    return float(rate) / lag if lag else 180.0
