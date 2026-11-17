"""Словарь произношения.

Запись: слово или фраза → как читать. Замена может содержать ударение
(«зам+ок») и фонемы IPA в двойных скобках: «[[ˈajtʲi]]». Словарь общий для
всех голосов и хранится в `<данные>/dictionary.json`.
"""

from __future__ import annotations

import json
import re
import threading
from datetime import datetime, timezone

from pydantic import BaseModel, Field, field_validator

from .config import settings

MAX_ENTRIES = 5000
_lock = threading.Lock()
_cache: tuple[float, list["Entry"], list] | None = None


class Entry(BaseModel):
    word: str = Field(min_length=1, max_length=100)
    say: str = Field(min_length=1, max_length=300)
    case_sensitive: bool = False
    note: str = Field(default="", max_length=200)

    @field_validator("word", "say")
    @classmethod
    def _strip(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("пустое значение")
        return value


def _path():
    return settings.data_dir / "dictionary.json"


def load() -> list[Entry]:
    return _compiled()[0]


def version() -> str:
    """Метка изменения словаря: входит в ключ кэша."""
    path = _path()
    return str(path.stat().st_mtime_ns) if path.is_file() else "0"


def save(entries: list[Entry]) -> list[Entry]:
    global _cache
    if len(entries) > MAX_ENTRIES:
        raise ValueError(f"В словаре больше {MAX_ENTRIES} записей.")
    seen: dict[str, Entry] = {}
    for entry in entries:
        key = entry.word if entry.case_sensitive else entry.word.lower()
        seen[key] = entry  # повтор слова — побеждает последняя запись
    data = {
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "entries": [e.model_dump() for e in seen.values()],
    }
    with _lock:
        tmp = _path().with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(_path())
        _cache = None
    return list(seen.values())


def _compiled() -> tuple[list[Entry], list]:
    global _cache
    path = _path()
    mtime = path.stat().st_mtime if path.is_file() else 0.0
    with _lock:
        if _cache is not None and _cache[0] == mtime:
            return _cache[1], _cache[2]
        entries: list[Entry] = []
        if path.is_file():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                entries = [Entry(**item) for item in raw.get("entries", [])]
            except (OSError, ValueError, TypeError):
                entries = []
        # Длинные фразы раньше коротких: «Санкт-Петербург» раньше «Санкт».
        rules = []
        for entry in sorted(entries, key=lambda e: len(e.word), reverse=True):
            flags = 0 if entry.case_sensitive else re.IGNORECASE
            pattern = re.compile(rf"(?<![\ẃ]){re.escape(entry.word)}(?![\ẃ])", flags)
            rules.append((pattern, entry.say))
        _cache = (mtime, entries, rules)
        return entries, rules


def apply(text: str) -> str:
    """Применить словарь к тексту. Замены не применяются повторно."""
    rules = _compiled()[1]
    if not rules:
        return text
    # Уже заменённые фрагменты прячутся, чтобы правила не цепляли друг друга.
    done: list[str] = []

    def hide(value: str) -> str:
        done.append(value)
        return chr(0xF500 + len(done) - 1)

    for pattern, say in rules:
        text = pattern.sub(lambda _m, s=say: hide(s), text)
    for index, value in enumerate(done):
        text = text.replace(chr(0xF500 + index), value)
    return text
