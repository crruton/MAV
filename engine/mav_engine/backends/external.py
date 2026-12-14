"""Внешний TTS-сервис с OpenAI-совместимым API (ADR-0017).

Нужен, когда тяжёлую модель нельзя держать рядом с движком: Qwen3-TTS,
CosyVoice, Voxtral и другие поднимаются отдельно (vllm, Docker) и отвечают
на `POST /v1/audio/speech`.

Настройки: MAV_EXTERNAL_URL, MAV_EXTERNAL_MODEL, MAV_EXTERNAL_VOICES,
MAV_EXTERNAL_KEY, MAV_EXTERNAL_TIMEOUT.
"""

from __future__ import annotations

import io
import json
import logging
import urllib.error
import urllib.request

import numpy as np

from .. import engines
from ..config import settings
from .base import BaseBackend, Voice

log = logging.getLogger("mav_engine.backends.external")


class ExternalBackend(BaseBackend):
    name = "external"
    engine = "external"
    supports_cloning = False
    cloning_method = "service"
    # Сервис сам решает, как обращаться с голосом.
    model: str = ""

    def _url(self) -> str:
        base = settings.external_url
        if not base:
            return ""
        if base.endswith("/v1/audio/speech"):
            return base
        return f"{base}/v1/audio/speech"

    def ready(self) -> bool:
        return bool(self._url())

    def install_hint(self) -> str:
        return (
            "Укажите MAV_EXTERNAL_URL, например http://127.0.0.1:8000. "
            "Сервис должен отвечать на POST /v1/audio/speech."
        )

    def voices(self) -> list[Voice]:
        if not self.ready():
            return []
        names = engines.external_voices()
        return [
            Voice(f"{self.engine}:{name}", name, "", "Внешний сервис")
            for name in names
        ]

    def sample_rate(self, voice: str) -> int:
        return 24000

    def speak(
        self,
        text,
        voice,
        speed=1.0,
        expressiveness=None,
        rhythm=None,
        reference=None,
        reference_text=None,
    ):
        url = self._url()
        if not url:
            raise RuntimeError(self.install_hint())
        payload = {
            "model": self.model or settings.external_model,
            "input": text,
            "voice": engines.native_voice(voice),
            "response_format": "wav",
            "speed": float(max(0.25, min(4.0, speed))),
        }
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if settings.external_key:
            headers["Authorization"] = f"Bearer {settings.external_key}"
        request = urllib.request.Request(url, data=data, headers=headers, method="POST")
        log.info("Внешний синтез: %s, голос %s", url, payload["voice"])
        try:
            with urllib.request.urlopen(request, timeout=settings.external_timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:500]
            raise RuntimeError(f"Внешний сервис ответил {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Внешний сервис недоступен: {exc.reason}") from exc
        if not raw:
            raise RuntimeError("Внешний сервис вернул пустой ответ.")
        import soundfile as sf

        try:
            sound, rate = sf.read(io.BytesIO(raw), dtype="float32", always_2d=True)
        except Exception as exc:  # noqa: BLE001 — формат ответа задаёт сервис
            raise RuntimeError(
                "Не удалось прочитать звук внешнего сервиса. Нужен WAV или MP3."
            ) from exc
        mono = sound.mean(axis=1).astype(np.float32)
        return mono, int(rate)
