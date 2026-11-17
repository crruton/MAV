"""Конвейер подготовки текста.

словарь → ударения из текста → латиница → нормализация → ё → RUAccent
(если есть) → фразы. Фонемы `[[…]]` прячутся на время нормализации: она не должна их
трогать.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .. import dictionary, stress
from ..config import settings
from . import accent as accent_mod
from .latin import read_latin
from .normalize import normalize, restore_yo
from .split import split

_BLOCK = re.compile(r"\[\[.*?\]\]")
_HIDE_BASE = 0xF000


@dataclass
class Prepared:
    original: str
    normalized: str
    accented: str
    segments: list[str] = field(default_factory=list)
    accent_applied: bool = False


def _hide_blocks(text: str) -> tuple[str, list[str]]:
    blocks: list[str] = []

    def hide(match: re.Match[str]) -> str:
        blocks.append(match.group(0))
        return f" {chr(_HIDE_BASE + len(blocks) - 1)} "

    return _BLOCK.sub(hide, text), blocks


def _show_blocks(text: str, blocks: list[str]) -> str:
    for index, block in enumerate(blocks):
        text = text.replace(chr(_HIDE_BASE + index), block)
    return re.sub(r" {2,}", " ", text).strip()


def prepare(
    text: str,
    use_accent: bool = True,
    use_dictionary: bool = True,
    voices: tuple[str, ...] = (),
) -> Prepared:
    """Полный проход подготовки текста к синтезу.

    Ударение в результате — U+0301 после гласной.
    """
    source = dictionary.apply(text, voices) if use_dictionary else text
    source = stress.to_acute(source)
    hidden, blocks = _hide_blocks(source)

    normalized = restore_yo(normalize(read_latin(hidden)))
    accented, applied = normalized, False
    if use_accent:
        accented, applied = accent_mod.accent(normalized)
        accented = stress.to_acute(accented)

    segments = [
        _show_blocks(segment, blocks)
        for segment in split(accented, limit=settings.max_segment_chars)
    ]
    return Prepared(
        original=text,
        normalized=_show_blocks(normalized, blocks),
        accented=_show_blocks(accented, blocks),
        segments=[s for s in segments if s],
        accent_applied=applied,
    )
