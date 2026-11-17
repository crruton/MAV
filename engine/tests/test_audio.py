"""Звук: форматы, громкость, проверка и очистка записи, подстройка."""

from __future__ import annotations

import io

import numpy as np
import pytest
import soundfile as sf

from mav_engine import audio
from mav_engine.voice_match import (
    RATIO_MAX,
    RATIO_MIN,
    band_levels,
    equalize,
    median_f0,
    pick_base,
    pitch_ratio,
    resample,
)
from tests.conftest import speech_like

RATE = 22050


def _ffmpeg_seconds(data: bytes) -> float:
    """Длительность полным декодированием: так читают браузеры."""
    import shutil
    import subprocess

    if not shutil.which("ffmpeg"):
        pytest.skip("нет ffmpeg")
    pcm = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", "pipe:0", "-f", "s16le", "-ac", "1", "-ar", str(RATE), "-"],
        input=data, capture_output=True, check=True,
    ).stdout
    return len(pcm) / 2 / RATE


def _tone(freq, seconds=2.0, rate=RATE):
    t = np.arange(int(rate * seconds), dtype=np.float32) / rate
    return (sum(np.sin(2 * np.pi * freq * k * t) / k for k in (1, 2, 3)) * 0.2).astype(np.float32)


class TestFormats:
    @pytest.mark.parametrize("fmt", ["wav", "mp3", "flac", "opus"])
    def test_decodable(self, fmt):
        data = audio.encode(_tone(150), RATE, fmt)
        decoded, rate = sf.read(io.BytesIO(data), dtype="float32")
        assert abs(len(decoded) / rate - 2.0) < 0.15

    def test_pcm_is_24k_16bit(self):
        data = audio.encode(_tone(150), RATE, "pcm")
        assert len(data) == pytest.approx(2.0 * audio.PCM_RATE * 2, rel=0.01)

    def test_wav_has_synthetic_mark(self):
        data = audio.encode(_tone(150), RATE, "wav", comment=audio.CLONED_MARK)
        with sf.SoundFile(io.BytesIO(data)) as handle:
            assert "Cloned voice" in handle.comment

    def test_unknown_format(self):
        with pytest.raises(ValueError):
            audio.encode(_tone(150), RATE, "wma")

    def test_mp3_pieces_concatenate(self):
        first = audio.strip_mp3_info(audio.encode(_tone(150), RATE, "mp3"))
        second = audio.strip_mp3_info(audio.encode(_tone(200), RATE, "mp3"))
        assert b"Xing" not in first[:400] and b"Xing" not in second[:400]
        assert abs(_ffmpeg_seconds(first + second) - 4.0) < 0.2

    def test_rate_change_keeps_pitch(self):
        moved = audio.change_rate(_tone(150), RATE, 24000)
        assert abs(median_f0(moved, 24000) - 150) < 3


class TestLoudness:
    def test_normalize_to_target(self):
        quiet = _tone(150) * 0.05
        out = audio.normalize_loudness(quiet, RATE)
        assert audio.db(float(np.sqrt(np.mean(out**2)))) == pytest.approx(-20, abs=1)

    def test_limit_keeps_peaks_below_ceiling(self):
        assert np.abs(audio.limit(_tone(150) * 8)).max() <= 0.97 + 1e-6


class TestRecording:
    def test_good_recording(self):
        report = audio.analyze_recording(speech_like(seconds=10), 16000)
        assert report["verdict"] in ("ok", "warn")
        assert report["speech_sec"] >= 4
        assert abs(report["f0_hz"] - 150) < 6

    def test_silence_is_bad(self):
        report = audio.analyze_recording(np.zeros(16000 * 5, dtype=np.float32), 16000)
        assert report["verdict"] == "bad"

    def test_clipping_detected(self):
        loud = np.clip(speech_like(seconds=10) * 20, -1, 1)
        report = audio.analyze_recording(loud, 16000)
        assert report["clipping_pct"] > 1
        assert any("перегруз" in i["text"].lower() for i in report["issues"])

    def test_clean_trims_silence_and_sets_peak(self):
        padded = np.concatenate([np.zeros(16000 * 2), speech_like(seconds=4), np.zeros(16000 * 2)])
        cleaned = audio.clean_recording(padded.astype(np.float32), 16000)
        assert len(cleaned) / 16000 < 5.0
        assert audio.db(float(np.abs(cleaned).max())) == pytest.approx(-3, abs=0.2)


class TestVoiceMatch:
    @pytest.mark.parametrize("freq", [95.0, 130.0, 210.0, 300.0])
    def test_median_f0(self, freq):
        assert abs(median_f0(_tone(freq), RATE) - freq) / freq < 0.03

    def test_silence_has_no_pitch(self):
        assert median_f0(np.zeros(RATE, dtype=np.float32), RATE) == 0.0

    def test_resample_shifts_pitch_and_length(self):
        shifted = resample(_tone(120.0), 1.25)
        assert abs(len(shifted) - 2.0 * RATE / 1.25) <= 1
        assert abs(median_f0(shifted, RATE) - 150.0) < 4

    def test_ratio_is_clamped(self):
        assert pitch_ratio(400.0, 100.0) == RATIO_MAX
        assert pitch_ratio(60.0, 120.0) == RATIO_MIN
        assert pitch_ratio(0.0, 120.0) == 1.0

    def test_pick_base_is_nearest(self):
        assert pick_base(105.0, {"denis": 125.0, "dmitri": 100.0}) == "dmitri"

    def test_equalize_moves_spectrum_toward_target(self):
        noise = np.random.default_rng(0).standard_normal(RATE * 2).astype(np.float32) * 0.1
        target = band_levels(noise, RATE)
        target[-3:] -= 6.0
        target -= target.mean()
        before = np.abs(band_levels(noise, RATE) - target).mean()
        after = np.abs(band_levels(equalize(noise, RATE, target.tolist()), RATE) - target).mean()
        assert after < before

    def test_tilt_brightens(self):
        noise = np.random.default_rng(0).standard_normal(RATE * 2).astype(np.float32) * 0.1
        bright = band_levels(equalize(noise, RATE, tilt_db=6), RATE)
        assert bright[-1] - bright[0] > band_levels(noise, RATE)[-1] - band_levels(noise, RATE)[0] + 6
