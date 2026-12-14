"""Движки: каталог, лицензии, согласие и необязательная установка."""

from __future__ import annotations

import pytest

from mav_engine import engines
from mav_engine.config import settings


@pytest.fixture(autouse=True)
def clean_consent():
    settings.consent_path.unlink(missing_ok=True)
    engines._write_json(settings.engine_state_path, {})
    yield
    settings.consent_path.unlink(missing_ok=True)
    engines._write_json(settings.engine_state_path, {})


def test_catalog_has_all_requested_engines():
    for engine_id in (
        "piper-ru", "qwen3-tts", "silero", "f5-tts", "chatterbox",
        "cosyvoice3", "omnivoice", "moss-tts", "espeech", "ogg-tts",
        "voxtral", "external",
    ):
        assert engine_id in engines.CATALOG


def test_prefixed_voice_maps_to_engine():
    assert engines.engine_of_voice("denis") == "piper-ru"
    assert engines.engine_of_voice("qwen3:Vivian") == "qwen3-tts"
    assert engines.engine_of_voice("chatterbox:default") == "chatterbox"
    assert engines.voice_id("silero", "baya") == "silero:baya"


def test_noncommercial_license_needs_consent():
    with pytest.raises(engines.LicenseConsentError):
        engines.require_consent("silero")
    record = engines.grant_consent("silero", "Иван", True)
    assert record["accepted"] and record["by"] == "Иван"
    engines.require_consent("silero")


def test_noncommercial_consent_needs_name_and_flag():
    with pytest.raises(ValueError):
        engines.grant_consent("silero", "", True)
    with pytest.raises(ValueError):
        engines.grant_consent("silero", "Иван", False)


def test_commercial_engine_needs_no_consent():
    assert engines.grant_consent("qwen3-tts", "", True)["accepted"] is True
    engines.require_consent("qwen3-tts")


def test_manual_engines_are_not_installable():
    assert engines.installable("cosyvoice3") is False
    assert "вручную" in engines.install_hint("cosyvoice3")
    with pytest.raises(ValueError):
        engines.start_install("cosyvoice3")
    with pytest.raises(ValueError):
        engines.start_install("piper-ru")


def test_consent_endpoint(client):
    response = client.post(
        "/v1/engines/silero/consent", json={"accepted": False, "by": ""}
    )
    assert response.status_code == 400
    response = client.post(
        "/v1/engines/silero/consent", json={"accepted": True, "by": "Иван"}
    )
    assert response.status_code == 200
    data = client.get("/v1/engines").json()["data"]
    silero = next(item for item in data if item["id"] == "silero")
    assert silero["consent_given"] is True
    assert silero["commercial"] is False


def test_engines_endpoint_lists_status(client):
    data = client.get("/v1/engines").json()["data"]
    ids = {item["id"] for item in data}
    assert {"piper-ru", "qwen3-tts", "external"} <= ids
    piper = next(item for item in data if item["id"] == "piper-ru")
    assert piper["kind"] == "bundled"


def test_install_rejects_manual_engine(client):
    response = client.post("/v1/engines/cosyvoice3/install")
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "not_installable"


def test_install_requires_consent(client):
    response = client.post("/v1/engines/silero/install")
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "consent_required"


def test_unknown_engine_is_404(client):
    assert client.post("/v1/engines/nope/install").status_code == 404
    assert client.get("/v1/engines/nope").status_code == 404


def test_unready_engine_speaks_clear_error():
    from mav_engine.backends._optional import CatalogBackend

    class NotReady(CatalogBackend):
        engine = "chatterbox"

        def _probe(self):
            raise ImportError("No module named 'chatterbox'")

    with pytest.raises(engines.EngineNotReady) as error:
        NotReady().speak("Тест", "chatterbox:default")
    assert "Chatterbox" in str(error.value)
    assert "chatterbox-tts" in str(error.value)


def test_unready_engine_is_409():
    from fastapi import HTTPException

    from mav_engine.api_v1 import _run

    def broken():
        raise engines.EngineNotReady("chatterbox", "нет пакета")

    with pytest.raises(HTTPException) as error:
        _run(broken)
    assert error.value.status_code == 409
    assert error.value.detail["code"] == "engine_not_ready"
