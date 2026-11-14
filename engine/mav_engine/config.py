"""Настройки движка. Читаются из переменных окружения."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _default_output_dir() -> Path:
    base = os.environ.get("MAV_DATA_DIR")
    if base:
        return Path(base) / "output"
    return Path.home() / ".mav" / "output"


def _default_model_dir() -> Path:
    base = os.environ.get("MAV_MODEL_DIR")
    if base:
        return Path(base)
    return Path.home() / ".mav" / "models"


@dataclass(frozen=True)
class Settings:
    port: int = field(default_factory=lambda: int(os.environ.get("MAV_PORT", "0")))
    default_backend: str = field(
        default_factory=lambda: os.environ.get("MAV_BACKEND", "auto")
    )
    output_dir: Path = field(default_factory=_default_output_dir)
    model_dir: Path = field(default_factory=_default_model_dir)
    max_segment_chars: int = field(
        default_factory=lambda: int(os.environ.get("MAV_MAX_SEGMENT_CHARS", "220"))
    )

    def __post_init__(self) -> None:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.model_dir.mkdir(parents=True, exist_ok=True)


settings = Settings()
