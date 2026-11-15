"""Бэкенды синтеза речи.

Каждый бэкенд реализует интерфейс BaseBackend. Выбор — по имени или auto.
"""

from __future__ import annotations

import logging

from .base import BaseBackend, Voice
from .stub import StubBackend

log = logging.getLogger("mav_engine.backends")

_REGISTRY: dict[str, type[BaseBackend]] = {
    "stub": StubBackend,
}

from .piper_ru import PiperRuBackend

_REGISTRY["piper-ru"] = PiperRuBackend

# kokoro_ru импортируется лениво: он тянет torch, которого может не быть.
try:
    from .kokoro_ru import KokoroRuBackend

    _REGISTRY["kokoro-ru"] = KokoroRuBackend
except Exception as exc:  # noqa: BLE001
    log.info("Бэкенд kokoro-ru недоступен при импорте: %s", exc)


_INSTANCES: dict[str, BaseBackend] = {}


def available_backends() -> list[str]:
    return sorted(_REGISTRY)


def _instance(name: str) -> BaseBackend:
    """Один экземпляр на бэкенд: модель в памяти живёт между запросами."""
    if name not in _INSTANCES:
        _INSTANCES[name] = _REGISTRY[name]()
    return _INSTANCES[name]


def get_backend(name: str) -> BaseBackend:
    """Получить бэкенд по имени. auto — первый готовый, иначе stub."""
    if name == "auto":
        for candidate in ("piper-ru", "kokoro-ru", "stub"):
            if candidate in _REGISTRY and _instance(candidate).ready():
                return _instance(candidate)
        return _instance("stub")

    if name not in _REGISTRY:
        raise ValueError(
            f"Неизвестный бэкенд «{name}». Доступны: {', '.join(available_backends())}"
        )
    return _instance(name)


def get_cloning_backend(preferred: BaseBackend) -> BaseBackend | None:
    """Бэкенд для клонирования.

    Выбранный бэкенд, если умеет. Иначе любой готовый, кроме заглушки:
    тон вместо голоса нельзя выдавать за клон.
    """
    if preferred.supports_cloning and preferred.ready():
        return preferred
    for name in available_backends():
        if name == "stub":
            continue
        impl = _instance(name)
        if impl.supports_cloning and impl.ready():
            return impl
    return None


__all__ = [
    "BaseBackend",
    "Voice",
    "available_backends",
    "get_backend",
    "get_cloning_backend",
]
