"""Реестр бэкендов синтеза.

Лёгкий piper-ru входит в сборку. Остальные движки подключаются лениво: модуль
импортируется только при первом обращении, тяжёлые библиотеки — внутри
`ready()`/`speak()`. Так установщик без torch стартует быстро.

Каталог и лицензии — `engines.py`. ADR-0016.
"""

from __future__ import annotations

import importlib
import logging

from .base import BaseBackend, Voice

log = logging.getLogger("mav_engine.backends")

# id движка -> (модуль, класс)
_REGISTRY: dict[str, tuple[str, str]] = {
    "piper-ru": ("piper_ru", "PiperRuBackend"),
    "stub": ("stub", "StubBackend"),
    "qwen3-tts": ("qwen3_tts", "Qwen3TTSBackend"),
    "silero": ("silero", "SileroBackend"),
    "f5-tts": ("f5_tts", "F5Backend"),
    "chatterbox": ("chatterbox", "ChatterboxBackend"),
    "cosyvoice3": ("cosyvoice3", "CosyVoiceBackend"),
    "omnivoice": ("omnivoice", "OmniVoiceBackend"),
    "moss-tts": ("moss_tts", "MossBackend"),
    "voxtral": ("voxtral", "VoxtralBackend"),
    "espeech": ("espeech", "ESpeechBackend"),
    "ogg-tts": ("ogg_tts", "OggBackend"),
    "external": ("external", "ExternalBackend"),
}
_INSTANCES: dict[str, BaseBackend] = {}


def _load(name: str) -> BaseBackend:
    from .. import engines

    if engines.known_engine(name) and engines.uses_runtime(name):
        from .worker import WorkerBackend

        return WorkerBackend(name)
    module_name, class_name = _REGISTRY[name]
    try:
        module = importlib.import_module(f".{module_name}", __name__)
    except Exception as exc:  # noqa: BLE001 — сломанная установка не должна ронять сервис
        log.exception("Не удалось импортировать бэкенд %s", name)
        return _Broken(name, str(exc))
    return getattr(module, class_name)()


class _Broken(BaseBackend):
    """Заглушка вместо сломанного бэкенда."""

    def __init__(self, name: str, error: str) -> None:
        self.name = name
        self.engine = name
        self.error = error

    def ready(self) -> bool:
        return False

    def install_hint(self) -> str:
        return f"Бэкенд «{self.name}» не загрузился: {self.error}"

    def voices(self) -> list[Voice]:
        return []

    def sample_rate(self, voice: str) -> int:
        return 24000

    def speak(self, text, voice, speed=1.0, expressiveness=None, rhythm=None,
              reference=None, reference_text=None):
        from .. import engines

        raise engines.EngineNotReady(self.name, self.error)


def _instance(name: str) -> BaseBackend:
    if name not in _INSTANCES:
        _INSTANCES[name] = _load(name)
    return _INSTANCES[name]


def reset(name: str | None = None) -> None:
    """Забыть экземпляры: после pip install модуль нужно импортировать заново."""
    if name is None:
        _INSTANCES.clear()
    else:
        _INSTANCES.pop(name, None)


def available_backends() -> list[str]:
    from .. import engines

    ids = ["stub"] if "stub" in _REGISTRY and _instance("stub").ready() else []
    for item in engines.CATALOG.values():
        if item.kind in ("bundled", "optional"):
            ids.append(item.id)
        elif item.kind == "external" and engines.external_ready():
            ids.append(item.id)
    return sorted(set(ids))


def get_backend(name: str) -> BaseBackend:
    from .. import engines

    if name in ("", "auto", None):
        piper = _instance("piper-ru")
        if piper.ready():
            return piper
        for item in engines.CATALOG.values():
            if item.kind == "optional" and item.id in _REGISTRY:
                candidate = _instance(item.id)
                if candidate.ready():
                    return candidate
        return _instance("stub")
    if name not in _REGISTRY:
        raise ValueError(
            f"Неизвестный бэкенд «{name}». Доступны: {', '.join(sorted(_REGISTRY))}"
        )
    return _instance(name)


def engine_status() -> list[dict]:
    """Готовность каждого движка для интерфейса."""
    from .. import engines

    out = []
    for item in engines.CATALOG.values():
        if item.id not in _REGISTRY:
            continue
        backend = _instance(item.id)
        try:
            ready = backend.ready()
        except Exception as exc:  # noqa: BLE001 — проверка не должна ронять список
            ready = False
            log.warning("Проверка движка %s: %s", item.id, exc)
        out.append(
            {
                "id": item.id,
                "ready": ready,
                "hint": "" if ready else backend.install_hint(),
                "name": backend.name,
            }
        )
    return out


def all_voices() -> list[Voice]:
    """Голоса всех локальных движков, включая неготовые (для каталога)."""
    from .. import engines

    out: list[Voice] = []
    for item in engines.CATALOG.values():
        if item.id not in _REGISTRY or item.kind in ("external", "unverified"):
            continue
        try:
            voices = _instance(item.id).voices()
        except Exception:  # noqa: BLE001
            voices = []
        if not voices:
            voices = [
                Voice(engines.voice_id(item.id, v.id), v.name, v.gender, v.description, item.id)
                for v in item.voices
            ]
        out.extend(voices)
    return out


__all__ = [
    "BaseBackend",
    "Voice",
    "all_voices",
    "available_backends",
    "engine_status",
    "get_backend",
    "reset",
]
