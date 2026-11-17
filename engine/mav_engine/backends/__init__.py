"""Бэкенды синтеза речи.

piper-ru — основной (ADR-0012). stub — тон вместо речи, для тестов и CI.
"""

from __future__ import annotations

from .base import BaseBackend, Voice
from .piper_ru import PiperRuBackend
from .stub import StubBackend

_REGISTRY: dict[str, type[BaseBackend]] = {
    "piper-ru": PiperRuBackend,
    "stub": StubBackend,
}
_INSTANCES: dict[str, BaseBackend] = {}


def available_backends() -> list[str]:
    return sorted(_REGISTRY)


def _instance(name: str) -> BaseBackend:
    """Один экземпляр на бэкенд: модель в памяти живёт между запросами."""
    if name not in _INSTANCES:
        _INSTANCES[name] = _REGISTRY[name]()
    return _INSTANCES[name]


def get_backend(name: str) -> BaseBackend:
    """Получить бэкенд по имени. auto — piper-ru, если готов, иначе stub."""
    if name == "auto":
        piper = _instance("piper-ru")
        return piper if piper.ready() else _instance("stub")
    if name not in _REGISTRY:
        raise ValueError(
            f"Неизвестный бэкенд «{name}». Доступны: {', '.join(available_backends())}"
        )
    return _instance(name)


__all__ = ["BaseBackend", "Voice", "available_backends", "get_backend"]
