"""Voxtral TTS через внешний vllm-omni (ADR-0017).

Локального пакета нет: сервер поднимается как `vllm serve` с плагином
vllm-omni. Русского языка у модели нет, поэтому в поставку она не входит.
"""

from __future__ import annotations

from .external import ExternalBackend


class VoxtralBackend(ExternalBackend):
    engine = "voxtral"
    name = "voxtral"
    model = "mistralai/Voxtral-4B-TTS-2603"
