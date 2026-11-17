"""Хранилище на диске: история озвучек и журнал своих голосов.

Профили голосов — в `voices.py`.

Формат простой и читаемый человеком: JSON и JSONL в папке данных.
Все записи идут под одной блокировкой — движок однопроцессный.
"""

from __future__ import annotations

import json
import re
import threading
from datetime import datetime, timezone
from pathlib import Path

from .config import settings

_lock = threading.Lock()

_ID_RE = re.compile(r"^[0-9a-f]{12}$")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def valid_id(value: str) -> bool:
    """Идентификатор приходит из URL. Проверка закрывает обход каталогов."""
    return bool(_ID_RE.match(value))


# --- История ---------------------------------------------------------------


def history_list() -> list[dict]:
    path = settings.history_path
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return data if isinstance(data, list) else []


def _history_write(items: list[dict]) -> None:
    tmp = settings.history_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(settings.history_path)


def history_add(entry: dict) -> None:
    with _lock:
        items = [entry, *history_list()]
        for old in items[settings.history_limit :]:
            _remove_audio(old.get("id", ""))
        _history_write(items[: settings.history_limit])


def history_delete(item_id: str) -> bool:
    with _lock:
        items = history_list()
        kept = [item for item in items if item.get("id") != item_id]
        if len(kept) == len(items):
            return False
        _history_write(kept)
        _remove_audio(item_id)
        return True


def prune_older_than(days: int) -> int:
    """Удалить озвучки старше days дней. Возвращает число удалённых."""
    from datetime import timedelta

    border = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
    with _lock:
        items = history_list()
        kept = [i for i in items if i.get("created_at", "") >= border]
        for old in items:
            if old not in kept:
                _remove_audio(old.get("id", ""))
        if len(kept) != len(items):
            _history_write(kept)
        return len(items) - len(kept)


def audio_path(item_id: str) -> Path | None:
    if not valid_id(item_id):
        return None
    path = settings.output_dir / f"{item_id}.wav"
    return path if path.is_file() else None


def _remove_audio(item_id: str) -> None:
    if not valid_id(item_id):
        return
    for suffix in (".wav", ".mp3", ".flac", ".ogg", ".aac"):
        (settings.output_dir / f"{item_id}{suffix}").unlink(missing_ok=True)


# --- Журнал клонирования ---------------------------------------------------


def journal_add(event: str, **fields) -> None:
    record = {"at": now(), "event": event, **fields}
    with _lock:
        with settings.journal_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def journal_list(limit: int = 200) -> list[dict]:
    path = settings.journal_path
    if not path.is_file():
        return []
    records = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return records[-limit:][::-1]
