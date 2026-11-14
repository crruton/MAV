"""Тесты HTTP-эндпоинтов движка.

Используют бэкенд stub, поэтому не требуют torch и моделей.
"""

from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient

# Заглушка по умолчанию, чтобы тесты не искали модели.
os.environ.setdefault("MAV_BACKEND", "stub")

from mav_engine.app import app  # noqa: E402


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


class TestHealth:
    def test_health_ok(self, client):
        response = client.get("/health")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ok"
        assert "version" in data
        assert "backends" in data

    def test_stub_in_backends(self, client):
        data = client.get("/health").json()
        assert "stub" in data["backends"]


class TestVoices:
    def test_voices_list(self, client):
        response = client.get("/voices?backend=stub")
        assert response.status_code == 200
        data = response.json()
        assert data["backend"] == "stub"
        assert len(data["voices"]) >= 2

    def test_voice_fields(self, client):
        voices = client.get("/voices?backend=stub").json()["voices"]
        for voice in voices:
            assert "id" in voice
            assert "name" in voice
            assert "gender" in voice


class TestTts:
    def test_synth_creates_file(self, client):
        response = client.post(
            "/tts",
            json={"text": "Привет, мир.", "voice": "sveta", "backend": "stub"},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["backend"] == "stub"
        assert data["duration_sec"] > 0
        assert data["sample_rate"] == 24000
        assert os.path.exists(data["path"])

    def test_synth_multiple_segments(self, client):
        response = client.post(
            "/tts",
            json={
                "text": "Первое. Второе. Третье.",
                "voice": "sveta",
                "backend": "stub",
            },
        )
        assert response.status_code == 200
        assert response.json()["segments"] == 3

    def test_empty_text_rejected(self, client):
        response = client.post("/tts", json={"text": "", "backend": "stub"})
        assert response.status_code == 422

    def test_unknown_backend_rejected(self, client):
        response = client.post(
            "/tts",
            json={"text": "Привет", "backend": "нет-такого"},
        )
        assert response.status_code == 400

    def test_speed_affects_duration(self, client):
        slow = client.post(
            "/tts",
            json={"text": "Привет мир", "backend": "stub", "speed": 0.5},
        ).json()
        fast = client.post(
            "/tts",
            json={"text": "Привет мир", "backend": "stub", "speed": 2.0},
        ).json()
        assert slow["duration_sec"] > fast["duration_sec"]


class TestPrepare:
    def test_prepare_shows_normalization(self, client):
        response = client.post(
            "/prepare",
            json={"text": "Встреча в 14:30, 5 книг."},
        )
        assert response.status_code == 200
        data = response.json()
        assert "четырнадцать" in data["normalized"]
        assert "пять книг" in data["normalized"]

    def test_prepare_returns_segments(self, client):
        data = client.post("/prepare", json={"text": "Раз. Два."}).json()
        assert len(data["segments"]) == 2
