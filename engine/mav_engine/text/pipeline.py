"""Конвейер подготовки текста: нормализация → ударения → сегменты."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..config import settings
from . import accent as accent_mod
from .normalize import normalize, restore_yo
from .split import split


@dataclass
class Prepared:
    original: str
    normalized: str
    accented: str
    segments: list[str] = field(default_factory=list)
    accent_applied: bool = False


def prepare(text: str, use_accent: bool = True) -> Prepared:
    """Полный проход подготовки текста к синтезу."""
    normalized = normalize(text)
    normalized = restore_yo(normalized)

    accented = normalized
    applied = False
    if use_accent:
        accented, applied = accent_mod.accent(normalized)

    segments = split(accented, limit=settings.max_segment_chars)

    return Prepared(
        original=text,
        normalized=normalized,
        accented=accented,
        segments=segments,
        accent_applied=applied,
    )
