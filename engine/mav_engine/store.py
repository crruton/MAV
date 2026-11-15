"""Хранилище на диске: история, профили голосов, журнал клонирования.

Формат простой и читаемый человеком: JSON и JSONL в папке данных.
Все записи идут под одной блокировкой — движок однопроцессный.
"""

from __future__ import annotations

import io
import json
import re
import shutil
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from .config import settings

_lock = threading.Lock()

# Границы длины референса. Короче — тембр не извлечь, длиннее — лишняя память.
REFERENCE_MIN_SEC = 3.0
REFERENCE_MAX_SEC = 90.0
REFERENCE_MAX_BYTES = 30 * 1024 * 1024

CUSTOM_PREFIX = "custom:"
_ID_RE = re.compile(r"^[0-9a-f]{12}$")


class ConsentError(ValueError):
    """Профиль без подтверждённого согласия. ADR-0007."""


def _now() -> str:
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


def audio_path(item_id: str) -> Path | None:
    if not valid_id(item_id):
        return None
    path = settings.output_dir / f"{item_id}.wav"
    return path if path.is_file() else None


def _remove_audio(item_id: str) -> None:
    if not valid_id(item_id):
        return
    for suffix in (".wav", ".mp3"):
        (settings.output_dir / f"{item_id}{suffix}").unlink(missing_ok=True)


# --- Журнал клонирования ---------------------------------------------------


def journal_add(event: str, **fields) -> None:
    record = {"at": _now(), "event": event, **fields}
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


# --- Профили голосов -------------------------------------------------------


def decode_reference(raw: bytes) -> tuple[np.ndarray, int]:
    """Прочитать референс и свести к моно float32."""
    import soundfile as sf

    if len(raw) > REFERENCE_MAX_BYTES:
        raise ValueError("Файл больше 30 МБ. Сократите запись.")
    try:
        audio, rate = sf.read(io.BytesIO(raw), dtype="float32", always_2d=True)
    except Exception as exc:  # noqa: BLE001 — формат файла от пользователя
        raise ValueError(
            "Не удалось прочитать аудио. Подходят WAV, FLAC, OGG."
        ) from exc
    mono = audio.mean(axis=1)
    duration = len(mono) / float(rate) if rate else 0.0
    if duration < REFERENCE_MIN_SEC:
        raise ValueError(
            f"Запись короче {REFERENCE_MIN_SEC:.0f} с. Нужно от 3 до 90 секунд речи."
        )
    if duration > REFERENCE_MAX_SEC:
        raise ValueError(
            f"Запись длиннее {REFERENCE_MAX_SEC:.0f} с. Нужно от 3 до 90 секунд речи."
        )
    return mono, int(rate)


def profile_create(
    *,
    name: str,
    consent_by: str,
    consent_confirmed: bool,
    audio: bytes,
) -> dict:
    """Создать профиль голоса. Без согласия профиль не создаётся."""
    name = name.strip()
    consent_by = consent_by.strip()
    if not consent_confirmed or not consent_by:
        raise ConsentError(
            "Нужно согласие владельца голоса: отметьте подтверждение и укажите, "
            "кто дал согласие."
        )
    if not name:
        raise ValueError("Укажите имя голоса.")

    mono, rate = decode_reference(audio)

    import soundfile as sf

    profile_id = uuid.uuid4().hex[:12]
    folder = settings.voices_dir / profile_id
    profile = {
        "id": profile_id,
        "name": name[:60],
        "created_at": _now(),
        "duration_sec": round(len(mono) / float(rate), 2),
        "sample_rate": rate,
        "consent": {
            "confirmed": True,
            "by": consent_by[:120],
            "at": _now(),
        },
    }
    with _lock:
        folder.mkdir(parents=True, exist_ok=False)
        sf.write(str(folder / "reference.wav"), mono, rate, subtype="PCM_16")
        (folder / "profile.json").write_text(
            json.dumps(profile, ensure_ascii=False, indent=1), encoding="utf-8"
        )
    journal_add(
        "profile_created",
        voice_id=profile_id,
        name=profile["name"],
        consent_by=profile["consent"]["by"],
    )
    return profile


def profile_list() -> list[dict]:
    profiles = []
    for folder in sorted(settings.voices_dir.iterdir()):
        profile = _profile_read(folder)
        if profile:
            profiles.append(profile)
    profiles.sort(key=lambda item: item.get("created_at", ""), reverse=True)
    return profiles


def _profile_read(folder: Path) -> dict | None:
    try:
        return json.loads((folder / "profile.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def profile_get(profile_id: str) -> tuple[dict, Path]:
    """Профиль и путь к референсу. Профиль без согласия не выдаётся."""
    if not valid_id(profile_id):
        raise KeyError(profile_id)
    folder = settings.voices_dir / profile_id
    profile = _profile_read(folder)
    reference = folder / "reference.wav"
    if profile is None or not reference.is_file():
        raise KeyError(profile_id)
    consent = profile.get("consent") or {}
    if not consent.get("confirmed") or not consent.get("by"):
        raise ConsentError(
            "У профиля нет записи о согласии. Синтез этим голосом запрещён."
        )
    return profile, reference


def profile_delete(profile_id: str) -> bool:
    if not valid_id(profile_id):
        return False
    folder = settings.voices_dir / profile_id
    profile = _profile_read(folder)
    if not folder.is_dir():
        return False
    with _lock:
        shutil.rmtree(folder, ignore_errors=True)
    journal_add(
        "profile_deleted",
        voice_id=profile_id,
        name=(profile or {}).get("name", ""),
    )
    return True
