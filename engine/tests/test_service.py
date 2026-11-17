"""Сервис: интерфейс, история, свои голоса, настройки, ключи, API v1."""

from __future__ import annotations

import base64
import io
import json

import numpy as np
import pytest
import soundfile as sf

from mav_engine import auth, config, store, voices
from mav_engine.config import settings
from tests.conftest import speech_like, wav_b64


def _clone(client, **overrides):
    payload = {
        "name": "Мой голос",
        "consent_by": "Иван Иванов",
        "consent_confirmed": True,
        "audio_base64": wav_b64(speech_like()),
        **overrides,
    }
    return client.post("/v1/voices/clone", json=payload)


def _speech(client, headers=None, **body):
    return client.post(
        "/v1/audio/speech", json={"input": "Привет.", "voice": "sveta", **body}, headers=headers
    )


def _f0(data: bytes) -> float:
    from mav_engine.voice_match import median_f0

    sound, rate = sf.read(io.BytesIO(data), dtype="float32")
    return median_f0(sound, rate)


class TestStatus:
    def test_health(self, client):
        data = client.get("/health").json()
        assert data["status"] == "ok" and data["backend"] == "stub"
        assert "mp3" in data["formats"]

    def test_ready(self, client):
        assert client.get("/ready").json()["status"] == "ready"

    def test_request_id_echoed_or_created(self, client):
        assert client.get("/health", headers={"X-Request-ID": "abc-1"}).headers["X-Request-ID"] == "abc-1"
        assert len(client.get("/health").headers["X-Request-ID"]) == 16

    def test_metrics(self, client):
        _speech(client)
        text = client.get("/metrics").text
        assert "mav_requests_total" in text and "mav_synth_seconds_bucket" in text

    def test_index_served(self, client):
        assert "MAV" in client.get("/").text


class TestUiFlow:
    def test_tts_lands_in_history_and_audio_served(self, client):
        made = client.post("/tts", json={"text": "Проверка истории.", "voice": "sveta"}).json()
        assert client.get("/history").json()["items"][0]["id"] == made["id"]
        response = client.get(made["url"])
        assert response.content[:4] == b"RIFF"
        with sf.SoundFile(io.BytesIO(response.content)) as handle:
            assert "Synthetic speech" in handle.comment

    @pytest.mark.parametrize("fmt", ["mp3", "flac", "opus"])
    def test_history_download_formats(self, client, fmt):
        made = client.post("/tts", json={"text": "Формат.", "voice": "sveta"}).json()
        assert client.get(f"{made['url']}?format={fmt}").status_code == 200

    def test_delete_removes_file(self, client):
        made = client.post("/tts", json={"text": "Удаление.", "voice": "sveta"}).json()
        assert client.delete(f"/history/{made['id']}").status_code == 200
        assert client.get(made["url"]).status_code == 404

    @pytest.mark.parametrize("bad", ["..%2F..%2Fetc", "ZZZZZZZZZZZZ", "abc"])
    def test_bad_id_rejected(self, client, bad):
        assert client.get(f"/audio/{bad}").status_code == 404

    def test_prepare_shows_stress_and_numbers(self, client):
        data = client.post("/prepare", json={"text": "Зам+ок в 14:30."}).json()
        assert "Зам+ок" in data["normalized"] and "четырнадцать" in data["normalized"]

    def test_speed_multiplier(self, client):
        slow = client.post("/tts", json={"text": "Привет мир", "voice": "sveta", "speed": 0.5}).json()
        fast = client.post("/tts", json={"text": "Привет мир", "voice": "sveta", "speed": 2.0}).json()
        assert slow["duration_sec"] > fast["duration_sec"]


class TestSpeechApi:
    @pytest.mark.parametrize("fmt", ["mp3", "wav", "flac", "opus", "pcm"])
    def test_formats(self, client, fmt):
        response = _speech(client, response_format=fmt)
        assert response.status_code == 200
        assert float(response.headers["X-MAV-Duration"]) > 0
        assert len(response.content) > 100

    def test_openai_voice_name_maps_to_default(self, client):
        response = _speech(client, voice="alloy", model="tts-1")
        assert response.headers["X-MAV-Voice"] == "sveta"

    def test_unknown_voice_is_404_openai_style(self, client):
        response = _speech(client, voice="nobody")
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "voice_not_found"

    def test_cache_hit_on_repeat(self, client):
        first = _speech(client, input="Кэш проверка.", response_format="wav")
        second = _speech(client, input="Кэш проверка.", response_format="wav")
        assert first.headers["X-MAV-Cache"] == "miss"
        assert second.headers["X-MAV-Cache"] == "hit"
        assert first.content == second.content

    def test_settings_override_changes_pitch(self, client):
        normal = _speech(client, input="Тон.", response_format="wav")
        higher = _speech(client, input="Тон.", response_format="wav", settings={"pitch": 4})
        assert _f0(higher.content) / _f0(normal.content) == pytest.approx(2 ** (4 / 12), rel=0.03)

    def test_bad_settings_rejected(self, client):
        assert _speech(client, settings={"pitch": 40}).status_code == 422
        assert _speech(client, settings={"nope": 1}).status_code == 422

    def test_speed_parameter(self, client):
        slow = _speech(client, input="Темп речи.", speed=0.5, response_format="wav")
        fast = _speech(client, input="Темп речи.", speed=2.0, response_format="wav")
        assert float(slow.headers["X-MAV-Duration"]) > float(fast.headers["X-MAV-Duration"])

    def test_ssml_break_adds_silence(self, client):
        plain = _speech(client, input="Раз. Два.", response_format="wav")
        paused = _speech(
            client, input='<speak>Раз.<break time="1500ms"/>Два.</speak>', response_format="wav"
        )
        assert float(paused.headers["X-MAV-Duration"]) - float(plain.headers["X-MAV-Duration"]) > 1.0

    def test_bad_ssml(self, client):
        assert _speech(client, input="<speak>не закрыт").json()["error"]["code"] == "ssml_invalid"

    def test_stream_wav(self, client):
        with client.stream(
            "POST", "/v1/audio/speech",
            json={"input": "Раз. Два. Три.", "voice": "sveta", "response_format": "wav", "stream": True},
        ) as response:
            body = b"".join(response.iter_bytes())
        assert body[:4] == b"RIFF" and len(body) > 44 + 24000

    def test_stream_mp3_decodes_whole(self, client):
        text = "Раз. Два. Три."
        with client.stream(
            "POST", "/v1/audio/speech",
            json={"input": text, "voice": "sveta", "response_format": "mp3", "stream": True},
        ) as response:
            body = b"".join(response.iter_bytes())
        whole = _speech(client, input=text, response_format="wav")
        from tests.test_audio import _ffmpeg_seconds

        assert b"Xing" not in body
        assert abs(_ffmpeg_seconds(body) - float(whole.headers["X-MAV-Duration"])) < 0.3

    def test_stream_opus_is_one_file(self, client):
        text = "Раз. Два. Три."
        with client.stream(
            "POST", "/v1/audio/speech",
            json={"input": text, "voice": "sveta", "response_format": "opus", "stream": True},
        ) as response:
            body = b"".join(response.iter_bytes())
        whole = _speech(client, input=text, response_format="wav")
        sound, rate = sf.read(io.BytesIO(body), dtype="float32")
        assert body.count(b"OpusHead") == 1
        assert abs(len(sound) / rate - float(whole.headers["X-MAV-Duration"])) < 0.2

    def test_stream_unsupported_format(self, client):
        assert _speech(client, stream=True, response_format="flac").status_code == 400

    def test_phonemize(self, client):
        data = client.post("/v1/phonemize", json={"text": "Раз. Два.", "voice": "sveta"}).json()
        assert len(data["segments"]) == 2


class TestVoiceSettings:
    def test_builtin_settings_saved_and_reset(self, client):
        patched = client.patch("/v1/voices/dima", json={"settings": {"pitch": 3, "speed": 1.2}}).json()
        assert patched["settings"]["pitch"] == 3 and patched["settings"]["speed"] == 1.2
        assert client.get("/v1/voices/dima").json()["settings"]["pitch"] == 3
        reset = client.patch("/v1/voices/dima", json={"reset": True}).json()
        assert reset["settings"]["pitch"] == 0

    def test_builtin_pitch_setting_applies(self, client):
        before = _f0(_speech(client, voice="dima", input="Тон.", response_format="wav").content)
        client.patch("/v1/voices/dima", json={"settings": {"pitch": -3}})
        after = _f0(_speech(client, voice="dima", input="Тон.", response_format="wav").content)
        client.patch("/v1/voices/dima", json={"reset": True})
        assert after / before == pytest.approx(2 ** (-3 / 12), rel=0.03)

    def test_builtin_cannot_be_renamed_or_deleted(self, client):
        assert client.patch("/v1/voices/dima", json={"name": "Х"}).status_code == 400
        assert client.delete("/v1/voices/dima").status_code == 400

    def test_preset_lifecycle(self, client):
        made = client.post(
            "/v1/voices", json={"name": "Дима быстро", "base_voice": "dima", "settings": {"speed": 1.5}}
        )
        assert made.status_code == 201
        preset = made.json()
        assert preset["kind"] == "preset" and preset["settings"]["base_voice"] == "dima"
        assert _speech(client, voice=preset["id"]).status_code == 200
        renamed = client.patch(f"/v1/voices/{preset['id']}", json={"name": "Дима бодро"}).json()
        assert renamed["name"] == "Дима бодро"
        assert client.delete(f"/v1/voices/{preset['id']}").status_code == 200
        assert _speech(client, voice=preset["id"]).status_code == 404

    def test_preset_needs_builtin_base(self, client):
        response = client.post("/v1/voices", json={"name": "Х", "base_voice": "custom:000000000000"})
        assert response.status_code == 400


class TestCloning:
    def test_no_consent_rejected_by_engine(self, client):
        assert _clone(client, consent_confirmed=False).status_code == 403
        assert _clone(client, consent_by="  ").status_code == 403

    def test_analyze_reports_quality(self, client):
        report = client.post("/v1/voices/analyze", json={"audio_base64": wav_b64(speech_like())}).json()
        assert report["verdict"] in ("ok", "warn") and "cleaned" in report
        silent = client.post(
            "/v1/voices/analyze", json={"audio_base64": wav_b64(np.zeros(16000 * 4, dtype=np.float32))}
        ).json()
        assert silent["verdict"] == "bad"

    def test_short_or_garbage_rejected(self, client):
        assert _clone(client, audio_base64=wav_b64(speech_like(seconds=1.5))).status_code == 400
        junk = base64.b64encode(b"not audio at all").decode()
        assert _clone(client, audio_base64=junk).status_code == 400

    def test_clone_follows_reference_pitch_and_is_marked(self, client):
        profile = _clone(client, audio_base64=wav_b64(speech_like(freq=110.0))).json()
        assert profile["kind"] == "clone" and abs(profile["reference"]["f0_hz"] - 110) < 5
        response = client.post("/tts", json={"text": "Тон.", "voice": profile["id"]})
        made = response.json()
        assert made["cloned"] is True
        with sf.SoundFile(made["path"]) as handle:
            assert "Cloned voice" in handle.comment
        sound, rate = sf.read(made["path"], dtype="float32")
        from mav_engine.voice_match import median_f0

        assert abs(median_f0(sound, rate) - 110) < 6
        events = [e["event"] for e in client.get("/journal").json()["items"]]
        assert "clone_synthesis" in events and "profile_created" in events

    def test_clone_settings_pitch_offset(self, client):
        profile = _clone(client, audio_base64=wav_b64(speech_like(freq=150.0))).json()
        client.patch(f"/v1/voices/{profile['id']}", json={"settings": {"pitch": 2}})
        shifted = _f0(_speech(client, voice=profile["id"], input="Тон.", response_format="wav").content)
        assert shifted == pytest.approx(150 * 2 ** (2 / 12), rel=0.04)

    def test_multipart_upload(self, client):
        raw = base64.b64decode(wav_b64(speech_like()))
        response = client.post(
            "/v1/voices/clone",
            data={"name": "Файлом", "consent_by": "Пётр", "consent_confirmed": "true",
                  "settings": json.dumps({"timbre_match": 0.5})},
            files={"audio": ("voice.wav", raw, "audio/wav")},
        )
        assert response.status_code == 201
        assert response.json()["settings"]["timbre_match"] == 0.5

    def test_replace_reference_is_journaled(self, client):
        profile = _clone(client).json()
        response = client.put(
            f"/v1/voices/{profile['id']}/reference",
            json={"audio_base64": wav_b64(speech_like(freq=200.0))},
        )
        assert abs(response.json()["reference"]["f0_hz"] - 200) < 8
        assert store.journal_list()[0]["event"] == "reference_replaced"

    def test_profile_without_consent_record_refused(self, client):
        profile = _clone(client).json()
        path = settings.voices_dir / profile["profile_id"] / "profile.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["consent"] = {}
        path.write_text(json.dumps(data), encoding="utf-8")
        assert _speech(client, voice=profile["id"]).status_code == 403

    def test_old_profile_is_migrated(self, client):
        """Профиль версии 0.1: без вида, настроек и анализа записи."""
        profile = _clone(client).json()
        path = settings.voices_dir / profile["profile_id"] / "profile.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        for field in ("kind", "settings", "reference", "updated_at"):
            data.pop(field)
        path.write_text(json.dumps(data), encoding="utf-8")
        assert _speech(client, voice=profile["id"]).status_code == 200

    def test_delete(self, client):
        profile = _clone(client).json()
        assert client.delete(f"/v1/voices/{profile['id']}").status_code == 200
        assert not (settings.voices_dir / profile["profile_id"]).exists()
        assert store.journal_list()[0]["event"] == "profile_deleted"


class TestDictionaryApi:
    def test_put_get(self, client):
        body = {"entries": [{"word": "MAV", "say": "мав"}, {"word": "замок", "say": "зам+ок"}]}
        assert client.put("/v1/dictionary", json=body).status_code == 200
        words = [e["word"] for e in client.get("/v1/dictionary").json()["entries"]]
        assert words == ["MAV", "замок"]
        segments = client.post("/v1/phonemize", json={"text": "MAV и замок."}).json()["segments"]
        assert "мав" in segments[0] and "замо́к" in segments[0]
        client.put("/v1/dictionary", json={"entries": []})

    def test_voice_entry_applies_to_its_voice_only(self, client):
        body = {"entries": [{"word": "ABC", "say": "абвгд", "voices": ["dima"]}]}
        client.put("/v1/dictionary", json=body)
        for_dima = client.post("/v1/phonemize", json={"text": "ABC.", "voice": "dima"}).json()
        for_sveta = client.post("/v1/phonemize", json={"text": "ABC.", "voice": "sveta"}).json()
        saved = client.get("/v1/dictionary").json()["entries"]
        client.put("/v1/dictionary", json={"entries": []})
        assert "абвгд" in for_dima["segments"][0]
        assert "абвгд" not in for_sveta["segments"][0]
        assert saved[0]["voices"] == ["dima"]

    def test_dictionary_change_invalidates_cache(self, client):
        first = _speech(client, input="ABC.", response_format="wav")
        client.put("/v1/dictionary", json={"entries": [{"word": "ABC", "say": "эй би си очень длинно"}]})
        second = _speech(client, input="ABC.", response_format="wav")
        client.put("/v1/dictionary", json={"entries": []})
        assert second.headers["X-MAV-Cache"] == "miss"
        assert len(second.content) > len(first.content)


class TestKeys:
    @pytest.fixture()
    def locked(self, monkeypatch):
        monkeypatch.setattr(config, "settings", type(settings)(token="секрет-123"))
        return {"Authorization": "Bearer %D1%81%D0%B5%D0%BA%D1%80%D0%B5%D1%82-123"}

    def _key(self, client, admin, **body):
        payload = {"name": "Бот", "scopes": ["tts"], "rate_per_min": 60, "max_chars": 1000, **body}
        made = client.post("/v1/keys", json=payload, headers=admin)
        assert made.status_code == 201
        return made.json()

    def test_locked_service_needs_key(self, client, locked):
        assert client.get("/v1/voices").status_code == 401
        assert client.get("/history").status_code == 401
        assert client.get("/health").json()["auth_required"] is True
        assert client.get("/v1/voices", headers=locked).status_code == 200
        assert client.get("/v1/voices", params={"key": "секрет-123"}).status_code == 200

    def test_key_lifecycle_and_scopes(self, client, locked):
        made = self._key(client, locked)
        assert made["key"].startswith("mav_") and "hash" not in made
        assert made["key"] not in (settings.data_dir / "api-keys.json").read_text()
        app_headers = {"Authorization": f"Bearer {made['key']}"}
        assert _speech(client, headers=app_headers).status_code == 200
        assert client.get("/v1/me", headers={"X-API-Key": made["key"]}).json()["kind"] == "key"
        # Права tts не дают управлять голосами и ключами.
        assert client.patch("/v1/voices/dima", json={"settings": {}}, headers=app_headers).status_code == 403
        assert client.get("/v1/keys", headers=app_headers).status_code == 403
        assert client.get("/history", headers=app_headers).status_code == 403
        # Отключение и удаление.
        client.patch(f"/v1/keys/{made['id']}", json={"active": False}, headers=locked)
        assert _speech(client, headers=app_headers).status_code == 401
        assert client.delete(f"/v1/keys/{made['id']}", headers=locked).status_code == 200

    def test_rate_limit(self, client, locked):
        made = self._key(client, locked, rate_per_min=2)
        headers = {"Authorization": f"Bearer {made['key']}"}
        codes = [_speech(client, headers=headers, input=f"Лимит {i}.").status_code for i in range(3)]
        assert codes == [200, 200, 429]
        limited = _speech(client, headers=headers)
        assert int(limited.headers["Retry-After"]) >= 1

    def test_char_limit_and_usage(self, client, locked):
        made = self._key(client, locked, max_chars=20)
        headers = {"Authorization": f"Bearer {made['key']}"}
        assert _speech(client, headers=headers, input="x" * 21).status_code == 413
        assert _speech(client, headers=headers, input="Коротко.").status_code == 200
        listed = {k["id"]: k for k in client.get("/v1/keys", headers=locked).json()["data"]}
        usage = listed[made["id"]]["usage"]
        assert usage["requests"] == 1 and usage["chars"] == len("Коротко.") and usage["audio_sec"] > 0

    def test_bad_scope_rejected(self, client, locked):
        response = client.post("/v1/keys", json={"name": "Х", "scopes": ["root"]}, headers=locked)
        assert response.status_code == 422

    def test_wrong_key(self, client, locked):
        assert _speech(client, headers={"Authorization": "Bearer mav_wrong"}).status_code == 401
        assert _speech(client, headers={"Authorization": "Bearer wrong"}).status_code == 401


    def test_limit_shared_between_instances(self, client, locked):
        """Второй экземпляр — другой поток со своим соединением к той же базе."""
        import threading

        made = self._key(client, locked, rate_per_min=1)
        principal = auth.Principal("key", made["name"], ("tts",), made["id"], 1, 0)
        auth.check_rate(principal)
        errors = []

        def other_instance():
            try:
                auth.check_rate(principal)
            except Exception as exc:  # noqa: BLE001
                errors.append(getattr(exc, "status_code", exc))

        thread = threading.Thread(target=other_instance)
        thread.start()
        thread.join()
        assert errors == [429]


class TestQueue:
    def test_busy_when_queue_full(self, client, monkeypatch):
        from mav_engine import synthesis

        monkeypatch.setattr(synthesis, "settings", type(settings)(workers=1, queue_limit=0))
        gate = synthesis.Gate()
        with gate.slot():
            with pytest.raises(synthesis.Busy):
                with gate.slot():
                    pass

    def test_busy_maps_to_503(self, client, monkeypatch):
        from mav_engine import synthesis

        def busy(*_args, **_kwargs):
            raise synthesis.Busy("занято", 7)

        monkeypatch.setattr(synthesis.synthesizer, "render", busy)
        response = _speech(client, input="Очередь занята уникально.")
        assert response.status_code == 503 and response.headers["Retry-After"] == "7"


def test_retention_prunes_old(client):
    made = client.post("/tts", json={"text": "Старое.", "voice": "sveta"}).json()
    items = store.history_list()
    for item in items:
        if item["id"] == made["id"]:
            item["created_at"] = "2000-01-01T00:00:00+00:00"
    store._history_write(items)
    assert store.prune_older_than(30) >= 1
    assert store.audio_path(made["id"]) is None


def test_keys_file_has_only_hashes(client):
    item, secret = auth.create_key(auth.KeyCreate(name="Файл"))
    assert secret not in (settings.data_dir / "api-keys.json").read_text()
    auth.delete_key(item["id"])


def test_voices_list_has_license_and_schema(client):
    data = client.get("/v1/voices").json()
    assert data["default"] == "sveta"
    assert {"license", "commercial", "settings", "kind"} <= set(data["data"][0])
    assert "pitch" in data["settings_schema"]["properties"]
    assert voices.VoiceSettings().expressiveness == pytest.approx(0.667)
