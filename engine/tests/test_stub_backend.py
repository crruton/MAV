"""Тесты бэкенда-заглушки."""

from __future__ import annotations

import numpy as np
import pytest

from mav_engine.backends.stub import SAMPLE_RATE, StubBackend


class TestStubBackend:
    def test_ready_and_voices(self):
        stub = StubBackend()
        assert stub.ready() is True
        assert {v.id for v in stub.voices()} == {"sveta", "dima"}
        assert stub.sample_rate("sveta") == SAMPLE_RATE

    def test_speak_returns_audio_in_range(self):
        audio, rate = StubBackend().speak("Привет мир", "sveta")
        assert rate == SAMPLE_RATE and audio.dtype == np.float32
        assert len(audio) > 0 and np.abs(audio).max() <= 1.0

    def test_longer_text_longer_audio(self):
        short, _ = StubBackend().speak("Привет", "sveta")
        long, _ = StubBackend().speak("Привет, это длинный текст", "sveta")
        assert len(long) > len(short)

    def test_speed_affects_length(self):
        slow, _ = StubBackend().speak("Привет мир", "sveta", speed=0.5)
        fast, _ = StubBackend().speak("Привет мир", "sveta", speed=2.0)
        assert len(slow) > len(fast)

    def test_empty_text(self):
        audio, _ = StubBackend().speak("", "sveta")
        assert len(audio) == 0

    def test_unknown_voice(self):
        with pytest.raises(ValueError):
            StubBackend().speak("Привет", "nobody")
