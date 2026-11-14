"""Тесты бэкенда-заглушки."""

from __future__ import annotations

import numpy as np

from mav_engine.backends.stub import SAMPLE_RATE, StubBackend


class TestStubBackend:
    def test_ready(self):
        assert StubBackend().ready() is True

    def test_voices(self):
        voices = StubBackend().voices()
        assert len(voices) == 2
        assert {v.id for v in voices} == {"sveta", "dima"}

    def test_synth_returns_audio(self):
        audio, rate = StubBackend().synth(["Привет"], "sveta")
        assert rate == SAMPLE_RATE
        assert len(audio) > 0
        assert audio.dtype == np.float32

    def test_audio_in_range(self):
        audio, _ = StubBackend().synth(["Привет мир"], "sveta")
        assert audio.max() <= 1.0
        assert audio.min() >= -1.0

    def test_longer_text_longer_audio(self):
        short, _ = StubBackend().synth(["Привет"], "sveta")
        long, _ = StubBackend().synth(["Привет, это длинный текст"], "sveta")
        assert len(long) > len(short)

    def test_speed_affects_length(self):
        slow, _ = StubBackend().synth(["Привет мир"], "sveta", speed=0.5)
        fast, _ = StubBackend().synth(["Привет мир"], "sveta", speed=2.0)
        assert len(slow) > len(fast)

    def test_empty_segments(self):
        audio, rate = StubBackend().synth([], "sveta")
        assert len(audio) == 0
        assert rate == SAMPLE_RATE

    def test_different_voices_differ(self):
        sveta, _ = StubBackend().synth(["Привет"], "sveta")
        dima, _ = StubBackend().synth(["Привет"], "dima")
        assert not np.array_equal(sveta, dima)
