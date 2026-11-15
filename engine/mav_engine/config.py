"""Настройки движка. Читаются из переменных окружения."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _data_dir() -> Path:
    base = os.environ.get("MAV_DATA_DIR")
    return Path(base) if base else Path.home() / ".mav"


def _default_model_dir() -> Path:
    base = os.environ.get("MAV_MODEL_DIR")
    return Path(base) if base else _data_dir() / "models"


def _default_web_dir() -> Path | None:
    """Папка интерфейса. Движок раздаёт её по HTTP (ADR-0006).

    Порядок: MAV_WEB_DIR, затем `web/` внутри пакета (сборка), затем
    `renderer/` в корне репозитория (запуск из исходников).
    """
    explicit = os.environ.get("MAV_WEB_DIR")
    here = Path(__file__).resolve().parent
    candidates = [Path(explicit)] if explicit else []
    candidates += [here / "web", here.parents[1] / "renderer"]
    for candidate in candidates:
        if (candidate / "index.html").is_file():
            return candidate
    return None


@dataclass(frozen=True)
class Settings:
    port: int = field(default_factory=lambda: int(os.environ.get("MAV_PORT", "0")))
    host: str = field(default_factory=lambda: os.environ.get("MAV_HOST", "127.0.0.1"))
    # Токен доступа к API. Пустой — проверка выключена (только loopback).
    token: str = field(default_factory=lambda: os.environ.get("MAV_TOKEN", ""))
    default_backend: str = field(
        default_factory=lambda: os.environ.get("MAV_BACKEND", "auto")
    )
    data_dir: Path = field(default_factory=_data_dir)
    model_dir: Path = field(default_factory=_default_model_dir)
    web_dir: Path | None = field(default_factory=_default_web_dir)
    max_segment_chars: int = field(
        default_factory=lambda: int(os.environ.get("MAV_MAX_SEGMENT_CHARS", "220"))
    )
    history_limit: int = field(
        default_factory=lambda: int(os.environ.get("MAV_HISTORY_LIMIT", "200"))
    )

    @property
    def output_dir(self) -> Path:
        return self.data_dir / "output"

    @property
    def voices_dir(self) -> Path:
        return self.data_dir / "voices"

    @property
    def history_path(self) -> Path:
        return self.data_dir / "history.json"

    @property
    def journal_path(self) -> Path:
        return self.data_dir / "clone-journal.jsonl"

    def __post_init__(self) -> None:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.voices_dir.mkdir(parents=True, exist_ok=True)
        self.model_dir.mkdir(parents=True, exist_ok=True)


settings = Settings()
