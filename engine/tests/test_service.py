"""Тесты сервиса: история, аудио, клонирование с согласием, токен."""

from __future__ import annotations

import base64
import io
import json

import numpy as np
import pytest
import soundfile as sf
from fastapi.testclient import TestClient

from mav_engine import app as app_module
from mav_engine import store
from mav_engine.app import app
from mav_engine.config import settings


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _reference(freq: float = 150.0, seconds: float = 4.0) -> str:
    rate = 16000
    t = np.arange(int(rate * seconds), dtype=np.float32) / rate
    buffer = io.BytesIO()
    sf.write(buffer, 0.4 * np.sin(2 * np.pi * freq * t), rate, format="WAV")
    return base64.b64encode(buffer.getvalue()).decode()


def _clone(client, **overrides):
    payload = {
        "name": "Мой голос",
        "consent_by": "Иван Иванов",
        "consent_confirmed": True,
        "audio_base64": _reference(),
        **overrides,
    }
    return client.post("/voices/custom", json=payload)


class TestHistoryAndAudio:
    def test_tts_lands_in_history(self, client):
        made = client.post("/tts", json={"text": "Проверка истории."}).json()
        items = client.get("/history").json()["items"]
        assert items[0]["id"] == made["id"]
        assert items[0]["text"] == "Проверка истории."
        assert "path" not in items[0]

    def test_audio_is_served(self, client):
        made = client.post("/tts", json={"text": "Отдача файла."}).json()
        response = client.get(made["url"])
        assert response.status_code == 200
        assert response.content[:4] == b"RIFF"

    def test_wav_has_synthetic_mark(self, client):
        made = client.post("/tts", json={"text": "Метка."}).json()
        with sf.SoundFile(made["path"]) as handle:
            assert "Synthetic speech" in handle.comment

    def test_delete_removes_file(self, client):
        made = client.post("/tts", json={"text": "Удаление."}).json()
        assert client.delete(f"/history/{made['id']}").status_code == 200
        assert client.get(made["url"]).status_code == 404
        assert client.delete(f"/history/{made['id']}").status_code == 404

    @pytest.mark.parametrize("bad", ["..%2F..%2Fetc", "ZZZZZZZZZZZZ", "abc"])
    def test_bad_id_rejected(self, client, bad):
        assert client.get(f"/audio/{bad}").status_code == 404


class TestCloning:
    def test_no_consent_rejected_by_engine(self, client):
        assert _clone(client, consent_confirmed=False).status_code == 403
        assert _clone(client, consent_by="  ").status_code == 403
        assert client.get("/voices/custom").json()["voices"] == []

    def test_short_reference_rejected(self, client):
        response = _clone(client, audio_base64=_reference(seconds=1.0))
        assert response.status_code == 400

    def test_garbage_audio_rejected(self, client):
        junk = base64.b64encode(b"not audio at all").decode()
        assert _clone(client, audio_base64=junk).status_code == 400

    def test_profile_created_and_listed(self, client):
        profile = _clone(client).json()
        assert profile["consent"]["by"] == "Иван Иванов"
        ids = [v["id"] for v in client.get("/voices").json()["voices"]]
        assert f"custom:{profile['id']}" in ids

    def test_clone_synthesis_marked_and_journaled(self, client):
        profile = _clone(client, name="Журнал").json()
        made = client.post(
            "/tts", json={"text": "Клон.", "voice": f"custom:{profile['id']}"}
        ).json()
        assert made["cloned"] is True
        assert made["voice_name"] == "Журнал"
        with sf.SoundFile(made["path"]) as handle:
            assert "Cloned voice" in handle.comment
        events = [e["event"] for e in client.get("/journal").json()["items"]]
        assert "clone_synthesis" in events
        assert "profile_created" in events

    def test_stub_follows_reference_pitch(self, client):
        low = _clone(client, audio_base64=_reference(freq=110.0)).json()
        made = client.post(
            "/tts", json={"text": "Тон.", "voice": f"custom:{low['id']}"}
        ).json()
        audio, rate = sf.read(made["path"], dtype="float32")
        spectrum = np.abs(np.fft.rfft(audio[: rate // 4]))
        peak = np.argmax(spectrum) * rate / (rate // 4)
        assert 95 < peak < 125

    def test_profile_without_consent_record_refused(self, client):
        """Запись согласия стёрли на диске — движок отказывает в синтезе."""
        profile = _clone(client).json()
        path = settings.voices_dir / profile["id"] / "profile.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["consent"] = {}
        path.write_text(json.dumps(data), encoding="utf-8")
        response = client.post(
            "/tts", json={"text": "Нет.", "voice": f"custom:{profile['id']}"}
        )
        assert response.status_code == 403

    def test_unknown_custom_voice(self, client):
        response = client.post(
            "/tts", json={"text": "Нет.", "voice": "custom:000000000000"}
        )
        assert response.status_code == 404

    def test_delete_profile(self, client):
        profile = _clone(client).json()
        assert client.delete(f"/voices/custom/{profile['id']}").status_code == 200
        assert not (settings.voices_dir / profile["id"]).exists()
        assert store.journal_list()[0]["event"] == "profile_deleted"


class TestToken:
    @pytest.fixture()
    def locked(self, monkeypatch):
        locked_settings = type(settings)(token="секрет-123")
        monkeypatch.setattr(app_module, "settings", locked_settings)

    def test_api_needs_token(self, client, locked):
        assert client.get("/voices").status_code == 401
        assert client.get("/history").status_code == 401
        assert client.post("/tts", json={"text": "Привет"}).status_code == 401

    def test_health_is_open_and_reports_auth(self, client, locked):
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json()["auth_required"] is True

    def test_bearer_and_query_key(self, client, locked):
        good = {"Authorization": "Bearer %D1%81%D0%B5%D0%BA%D1%80%D0%B5%D1%82-123"}
        assert client.get("/voices", headers=good).status_code == 200
        assert client.get("/voices", params={"key": "секрет-123"}).status_code == 200
        assert client.get("/voices?key=wrong").status_code == 401
        bad = {"Authorization": "Bearer wrong"}
        assert client.get("/voices", headers=bad).status_code == 401


class TestWeb:
    def test_index_served(self, client):
        response = client.get("/")
        assert response.status_code == 200
        assert "MAV" in response.text


class TestVoiceMatch:
    """Подстройка под голос: измерение тона, сдвиг, эквалайзер."""

    @staticmethod
    def _tone(freq, rate=22050, seconds=2.0):
        t = np.arange(int(rate * seconds), dtype=np.float32) / rate
        # Гармоники делают сигнал похожим на голос, а не на чистый тон.
        return sum(np.sin(2 * np.pi * freq * k * t) / k for k in (1, 2, 3)).astype(
            np.float32
        ) * 0.2, rate

    @pytest.mark.parametrize("freq", [95.0, 130.0, 210.0, 300.0])
    def test_median_f0(self, freq):
        from mav_engine.voice_match import median_f0

        audio, rate = self._tone(freq)
        assert abs(median_f0(audio, rate) - freq) / freq < 0.03

    def test_silence_has_no_pitch(self):
        from mav_engine.voice_match import median_f0

        assert median_f0(np.zeros(22050, dtype=np.float32), 22050) == 0.0

    def test_resample_shifts_pitch_and_length(self):
        from mav_engine.voice_match import median_f0, resample

        audio, rate = self._tone(120.0)
        shifted = resample(audio, 1.25)
        assert abs(len(shifted) - len(audio) / 1.25) <= 1
        assert abs(median_f0(shifted, rate) - 150.0) < 4

    def test_ratio_is_clamped(self):
        from mav_engine.voice_match import RATIO_MAX, RATIO_MIN, pitch_ratio

        assert pitch_ratio(400.0, 100.0) == RATIO_MAX
        assert pitch_ratio(60.0, 120.0) == RATIO_MIN
        assert pitch_ratio(0.0, 120.0) == 1.0

    def test_pick_base_is_nearest(self):
        from mav_engine.voice_match import pick_base

        assert pick_base(105.0, {"denis": 125.0, "dmitri": 100.0}) == "dmitri"
        assert pick_base(0.0, {"denis": 125.0, "dmitri": 100.0}) == "denis"

    def test_equalize_moves_spectrum_toward_target(self):
        from mav_engine.voice_match import band_levels, equalize

        rng = np.random.default_rng(0)
        noise = rng.standard_normal(22050 * 2).astype(np.float32) * 0.1
        target = band_levels(noise, 22050)
        target[-3:] -= 6.0  # цель глуше на верхах
        target -= target.mean()
        before = np.abs(band_levels(noise, 22050) - target).mean()
        after = np.abs(band_levels(equalize(noise, 22050, target.tolist()), 22050) - target).mean()
        assert after < before


class TestCatalog:
    def test_four_voices_one_bundled_default(self):
        from mav_engine import models

        assert list(models.CATALOG) == ["denis", "dmitri", "irina", "ruslan"]
        assert models.CATALOG[models.DEFAULT_VOICE].commercial is True

    def test_restricted_voices_are_flagged(self):
        from mav_engine import models

        flags = {voice: spec.commercial for voice, spec in models.CATALOG.items()}
        assert flags == {"denis": True, "dmitri": True, "irina": False, "ruslan": False}

    def test_status_reports_license(self, client):
        items = {m["voice"]: m for m in client.get("/models").json()["models"]}
        assert items["ruslan"]["license"] == "CC BY-NC-SA 4.0"
        assert items["ruslan"]["commercial"] is False

    def test_unknown_voice_download_rejected(self, client):
        assert client.post("/models/nobody/download").status_code == 404
