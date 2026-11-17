"""Общие фикстуры тестов.

Данные тестов идут во временную папку, а не в ~/.mav пользователя.
Переменные задаются до импорта движка: настройки читаются один раз.
"""

import base64
import io
import os
import tempfile

import numpy as np
import pytest

os.environ["MAV_DATA_DIR"] = tempfile.mkdtemp(prefix="mav-test-")
os.environ["MAV_BACKEND"] = "stub"
os.environ["MAV_PRELOAD"] = "0"
os.environ["MAV_LOG_FORMAT"] = "text"
os.environ.pop("MAV_TOKEN", None)


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient

    from mav_engine.app import app

    with TestClient(app) as c:
        yield c


def speech_like(freq: float = 150.0, seconds: float = 10.0, rate: int = 16000) -> np.ndarray:
    """Похоже на речь: тон с гармониками и паузами каждые полсекунды."""
    t = np.arange(int(rate * seconds), dtype=np.float32) / rate
    tone = sum(np.sin(2 * np.pi * freq * k * t) / k for k in (1, 2, 3)) * 0.25
    gate = (np.floor(t * 2) % 2 == 0).astype(np.float32)
    noise = np.random.default_rng(1).normal(0, 0.001, len(t))
    return (tone * gate + noise).astype(np.float32)


def wav_b64(audio: np.ndarray, rate: int = 16000) -> str:
    import soundfile as sf

    buffer = io.BytesIO()
    sf.write(buffer, audio, rate, format="WAV")
    return base64.b64encode(buffer.getvalue()).decode()
