"""Подстройка синтеза под запись голоса: высота тона и окраска.

Это не нейросетевой клон. Метод лёгкий и работает на любом процессоре:

1. По записи измеряются основной тон (F0) и средний спектр.
2. Из встроенных голосов выбирается ближайший по тону.
3. Речь синтезируется медленнее или быстрее и пересчитывается по частоте:
   тон и форманты сдвигаются вместе, темп остаётся заданным.
4. Эквалайзер приближает средний спектр к спектру записи.

Результат похож по высоте и окраске, но манеру речи и тембр в точности не
повторяет. См. ADR-0010. Те же функции дают высоту и тембр встроенным
голосам (ADR-0012).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

F0_MIN, F0_MAX = 70.0, 400.0
# Пределы сдвига тона. Дальше голос звучит неестественно.
RATIO_MIN, RATIO_MAX = 0.75, 1.4
EQ_LIMIT_DB = 8.0
# Границы полос эквалайзера, Гц.
BANDS = np.array([80, 160, 250, 400, 630, 1000, 1600, 2500, 4000, 6300, 10000])


def read_mono(path: Path) -> tuple[np.ndarray, int]:
    import soundfile as sf

    audio, rate = sf.read(str(path), dtype="float32", always_2d=True)
    return audio.mean(axis=1), int(rate)


def median_f0(audio: np.ndarray, rate: int) -> float:
    """Медиана основного тона по звонким кадрам. 0 — тон не найден."""
    frame = int(rate * 0.04)
    hop = int(rate * 0.02)
    if len(audio) < frame * 2:
        return 0.0
    low, high = int(rate / F0_MAX), int(rate / F0_MIN)
    energy_floor = 0.1 * float(np.sqrt(np.mean(audio**2)) + 1e-9)
    window = np.hanning(frame)
    values = []
    for start in range(0, len(audio) - frame, hop):
        chunk = audio[start : start + frame]
        if np.sqrt(np.mean(chunk**2)) < energy_floor:
            continue
        chunk = (chunk - chunk.mean()) * window
        # Автокорреляция через БПФ: быстро и без зависимостей.
        spectrum = np.fft.rfft(chunk, frame * 2)
        corr = np.fft.irfft(spectrum * np.conj(spectrum))[:frame]
        if corr[0] <= 0 or high >= frame:
            continue
        lag = low + int(np.argmax(corr[low:high]))
        # Слабый пик — кадр глухой (шипящие, шум).
        if corr[lag] / corr[0] < 0.45:
            continue
        values.append(rate / lag)
    return float(np.median(values)) if len(values) >= 5 else 0.0


def band_levels(audio: np.ndarray, rate: int) -> np.ndarray:
    """Средняя энергия по полосам, дБ, относительно общей."""
    size = 2048
    if len(audio) < size:
        return np.zeros(len(BANDS) - 1)
    frames = len(audio) // size
    blocks = audio[: frames * size].reshape(frames, size) * np.hanning(size)
    power = (np.abs(np.fft.rfft(blocks, axis=1)) ** 2).mean(axis=0)
    freqs = np.fft.rfftfreq(size, 1.0 / rate)
    levels = []
    for lo, hi in zip(BANDS[:-1], BANDS[1:]):
        mask = (freqs >= lo) & (freqs < hi)
        levels.append(power[mask].mean() if mask.any() else 1e-12)
    levels = 10 * np.log10(np.array(levels) + 1e-12)
    return levels - levels.mean()


def analyze(path: Path) -> dict:
    audio, rate = read_mono(path)
    return {"f0": median_f0(audio, rate), "bands": band_levels(audio, rate).tolist()}


def pick_base(target_f0: float, base_f0: dict[str, float]) -> str:
    """Ближайший встроенный голос по тону (в логарифмической шкале)."""
    known = {voice: f0 for voice, f0 in base_f0.items() if f0 > 0}
    if not known or target_f0 <= 0:
        return next(iter(base_f0))
    return min(known, key=lambda voice: abs(np.log(known[voice] / target_f0)))


def pitch_ratio(target_f0: float, base_f0: float) -> float:
    if target_f0 <= 0 or base_f0 <= 0:
        return 1.0
    return float(np.clip(target_f0 / base_f0, RATIO_MIN, RATIO_MAX))


def resample(audio: np.ndarray, ratio: float) -> np.ndarray:
    """Сжать сигнал в ratio раз по времени: тон и форманты растут в ratio раз."""
    if abs(ratio - 1.0) < 1e-3 or len(audio) < 16:
        return audio
    target = max(16, int(round(len(audio) / ratio)))
    spectrum = np.fft.rfft(audio)
    bins = target // 2 + 1
    out = np.zeros(bins, dtype=complex)
    keep = min(bins, len(spectrum))
    out[:keep] = spectrum[:keep]
    return (np.fft.irfft(out, target) * (target / len(audio))).astype(np.float32)


def equalize(
    audio: np.ndarray,
    rate: int,
    target_bands: list[float] | None = None,
    strength: float = 1.0,
    tilt_db: float = 0.0,
) -> np.ndarray:
    """Эквалайзер по полосам.

    target_bands — приблизить средний спектр к целевому с силой strength.
    tilt_db — наклон: плюс делает голос ярче, минус — глуше.
    """
    if len(audio) < 4096 or (not target_bands and not tilt_db):
        return audio
    gains = np.zeros(len(BANDS) - 1)
    if target_bands:
        gains += np.clip(
            np.array(target_bands) - band_levels(audio, rate), -EQ_LIMIT_DB, EQ_LIMIT_DB
        ) * float(np.clip(strength, 0.0, 1.0))
    if tilt_db:
        gains += np.linspace(-tilt_db, tilt_db, len(gains))
    centers = np.sqrt(BANDS[:-1] * BANDS[1:])
    freqs = np.fft.rfftfreq(len(audio), 1.0 / rate)
    # Плавная кривая по логарифму частоты, за краями — крайние значения.
    curve = np.interp(np.log(np.maximum(freqs, 1.0)), np.log(centers), gains)
    shaped = np.fft.irfft(np.fft.rfft(audio) * 10 ** (curve / 20), len(audio))
    peak = float(np.abs(shaped).max())
    if peak > 0.95:
        shaped = shaped * (0.95 / peak)
    return shaped.astype(np.float32)
