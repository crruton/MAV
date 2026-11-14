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

# kokoro_ru импортируется лениво: он тянет torch, которого может не быть.
try:
    from .kokoro_ru import KokoroRuBackend

    _REGISTRY["kokoro-ru"] = KokoroRuBackend
except Exception as exc:  # noqa: BLE001
    log.info("Бэкенд kokoro-ru недоступен при импорте: %s", exc)


def available_backends() -> list[str]:
    return sorted(_REGISTRY)


def get_backend(name: str) -> BaseBackend:
    """Получить бэкенд по имени. auto — первый готовый, иначе stub."""
    if name == "auto":
        for candidate in ("kokoro-ru", "stub"):
            impl = _REGISTRY.get(candidate)
            if impl is None:
                continue
            instance = impl()
            if instance.ready():
                return instance
        return StubBackend()

    impl = _REGISTRY.get(name)
    if impl is None:
        raise ValueError(
            f"Неизвестный бэкенд «{name}». Доступны: {', '.join(available_backends())}"
        )
    return impl()


__all__ = ["BaseBackend", "Voice", "available_backends", "get_backend"]
