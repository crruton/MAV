"""Доступ к API: ключ администратора и ключи приложений (ADR-0013).

| Кто | Чем входит | Что может |
|---|---|---|
| Администратор | `MAV_TOKEN` | всё |
| Локальный пользователь | без ключа, если `MAV_TOKEN` пуст (только loopback) | всё |
| Приложение | ключ `mav_…` | по правам ключа: `tts`, `voices`, `admin` |

Ключ приложения показывается один раз. На диске — только SHA-256.
Ключ передаётся заголовком `Authorization: Bearer`, `X-API-Key` или `?key=`.

Лимиты и учёт использования — в SQLite `<данные>/usage.db`. Несколько
экземпляров MAV на общем томе видят один лимит и общие счётчики (ADR-0013).
"""

from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass, field
from urllib.parse import unquote

from fastapi import HTTPException, Request
from pydantic import BaseModel, Field, field_validator

from . import config, metrics, store

SCOPES = ("tts", "voices", "admin")
KEY_PREFIX = "mav_"
_lock = threading.Lock()
_local = threading.local()


class KeyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    scopes: list[str] = Field(default_factory=lambda: ["tts"])
    rate_per_min: int = Field(60, ge=0, le=100000, description="0 — без лимита")
    max_chars: int = Field(5000, ge=0, le=200000, description="0 — общий предел сервиса")

    @field_validator("scopes")
    @classmethod
    def _scopes(cls, value: list[str]) -> list[str]:
        unknown = [s for s in value if s not in SCOPES]
        if unknown or not value:
            raise ValueError(f"Права: {', '.join(SCOPES)}")
        return sorted(set(value))


class KeyUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=60)
    scopes: list[str] | None = None
    rate_per_min: int | None = Field(None, ge=0, le=100000)
    max_chars: int | None = Field(None, ge=0, le=200000)
    active: bool | None = None

    @field_validator("scopes")
    @classmethod
    def _scopes(cls, value: list[str] | None) -> list[str] | None:
        return None if value is None else KeyCreate._scopes(value)


@dataclass
class Principal:
    kind: str  # admin | local | key
    name: str
    scopes: tuple[str, ...] = SCOPES
    key_id: str = ""
    rate_per_min: int = 0
    max_chars: int = 0
    extra: dict = field(default_factory=dict)

    def allows(self, scope: str) -> bool:
        return "admin" in self.scopes or scope in self.scopes


def _path():
    return config.settings.data_dir / "api-keys.json"


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def _read() -> list[dict]:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return data if isinstance(data, list) else []


def _write(items: list[dict]) -> None:
    path = _path()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    try:
        tmp.chmod(0o600)
    except OSError:
        pass
    tmp.replace(path)


def public(item: dict) -> dict:
    return {k: v for k, v in item.items() if k != "hash"}


def list_keys() -> list[dict]:
    usage = _usage_rows()
    items = []
    for item in _read():
        row = usage.get(item["id"])
        if row:
            item["usage"] = {"requests": row[0], "chars": row[1], "audio_sec": round(row[2], 2)}
            item["last_used_at"] = row[3]
        items.append(public(item))
    return items


def create_key(data: KeyCreate) -> tuple[dict, str]:
    secret = KEY_PREFIX + secrets.token_urlsafe(24)
    item = {
        "id": uuid.uuid4().hex[:8],
        "name": data.name.strip(),
        "prefix": secret[:10],
        "hash": _hash(secret),
        "scopes": data.scopes,
        "rate_per_min": data.rate_per_min,
        "max_chars": data.max_chars,
        "active": True,
        "created_at": store.now(),
        "last_used_at": None,
        "usage": {"requests": 0, "chars": 0, "audio_sec": 0.0},
    }
    with _lock:
        items = _read()
        items.append(item)
        _write(items)
    return public(item), secret


def update_key(key_id: str, data: KeyUpdate) -> dict:
    with _lock:
        items = _read()
        for item in items:
            if item["id"] == key_id:
                for name, value in data.model_dump(exclude_none=True).items():
                    item[name] = value.strip() if isinstance(value, str) else value
                _write(items)
                return public(item)
    raise KeyError(key_id)


def delete_key(key_id: str) -> bool:
    with _lock:
        items = _read()
        kept = [k for k in items if k["id"] != key_id]
        if len(kept) == len(items):
            return False
        _write(kept)
    with _db() as db:
        db.execute("DELETE FROM buckets WHERE key_id = ?", (key_id,))
        db.execute("DELETE FROM usage WHERE key_id = ?", (key_id,))
    return True


def _given(request: Request) -> str:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        # Интерфейс кодирует ключ процентами: заголовки не несут кириллицу.
        return unquote(header[7:].strip())
    return request.headers.get("x-api-key", "") or request.query_params.get("key", "")


def authenticate(request: Request) -> Principal:
    cached = getattr(request.state, "principal", None)
    if cached is not None:
        return cached
    given = _given(request)
    admin_token = config.settings.token
    principal: Principal | None = None
    if given:
        if admin_token and secrets.compare_digest(given.encode(), admin_token.encode()):
            principal = Principal("admin", "администратор")
        elif given.startswith(KEY_PREFIX):
            digest = _hash(given)
            for item in _read():
                if secrets.compare_digest(item["hash"], digest) and item.get("active", True):
                    principal = Principal(
                        "key", item["name"], tuple(item["scopes"]), item["id"],
                        item.get("rate_per_min", 0), item.get("max_chars", 0),
                    )
                    break
    elif not admin_token:
        principal = Principal("local", "локальный пользователь")
    if principal is None:
        metrics.inc("mav_auth_failed_total")
        raise HTTPException(
            status_code=401,
            detail="Нужен ключ доступа MAV.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    request.state.principal = principal
    return principal


def require(scope: str):
    def dependency(request: Request) -> Principal:
        principal = authenticate(request)
        if not principal.allows(scope):
            raise HTTPException(status_code=403, detail=f"У ключа нет права «{scope}».")
        return principal

    return dependency


# --- общее хранилище лимитов и учёта ---------------------------------------


def _db() -> sqlite3.Connection:
    """Соединение на поток. WAL: читатели не ждут писателя."""
    path = str(config.settings.data_dir / "usage.db")
    db = getattr(_local, "db", None)
    if db is None or getattr(_local, "path", None) != path:
        db = sqlite3.connect(path, timeout=10, isolation_level=None)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA busy_timeout=10000")
        fresh = db.execute(
            "SELECT count(*) FROM sqlite_master WHERE name = 'usage'"
        ).fetchone()[0] == 0
        db.execute(
            "CREATE TABLE IF NOT EXISTS buckets (key_id TEXT PRIMARY KEY, tokens REAL, updated REAL)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS usage (key_id TEXT PRIMARY KEY, requests INTEGER, "
            "chars INTEGER, audio_sec REAL, last_used TEXT)"
        )
        if fresh:
            # Счётчики версии 0.2.0 жили в api-keys.json: переносим один раз.
            for item in _read():
                u = item.get("usage") or {}
                if u.get("requests"):
                    db.execute(
                        "INSERT OR IGNORE INTO usage VALUES (?, ?, ?, ?, ?)",
                        (item["id"], u.get("requests", 0), u.get("chars", 0),
                         u.get("audio_sec", 0.0), item.get("last_used_at")),
                    )
        _local.db, _local.path = db, path
    return db


def _usage_rows() -> dict[str, tuple]:
    rows = _db().execute("SELECT key_id, requests, chars, audio_sec, last_used FROM usage")
    return {row[0]: row[1:] for row in rows}


def check_rate(principal: Principal) -> None:
    """Лимит запросов ключа: ведро токенов, rate_per_min в минуту.

    Ведро хранится в SQLite и общее для всех экземпляров на одном томе.
    """
    if principal.kind != "key" or not principal.rate_per_min:
        return
    capacity = float(principal.rate_per_min)
    now = time.time()
    db = _db()
    db.execute("BEGIN IMMEDIATE")
    try:
        row = db.execute(
            "SELECT tokens, updated FROM buckets WHERE key_id = ?", (principal.key_id,)
        ).fetchone()
        tokens, last = row if row else (capacity, now)
        tokens = min(capacity, tokens + max(0.0, now - last) * capacity / 60.0)
        allowed = tokens >= 1.0
        db.execute(
            "INSERT OR REPLACE INTO buckets VALUES (?, ?, ?)",
            (principal.key_id, tokens - 1.0 if allowed else tokens, now),
        )
        db.execute("COMMIT")
    except Exception:
        db.execute("ROLLBACK")
        raise
    if not allowed:
        wait = int((1.0 - tokens) * 60.0 / capacity) + 1
        metrics.inc("mav_rate_limited_total")
        raise HTTPException(
            status_code=429,
            detail=f"Лимит ключа: {principal.rate_per_min} запросов в минуту.",
            headers={"Retry-After": str(wait)},
        )


def check_chars(principal: Principal, text: str) -> None:
    limit = config.settings.max_chars
    if principal.kind == "key" and principal.max_chars:
        limit = min(limit, principal.max_chars)
    if len(text) > limit:
        raise HTTPException(status_code=413, detail=f"Текст длиннее {limit} символов.")


def record_usage(principal: Principal, chars: int, audio_sec: float) -> None:
    if principal.kind != "key":
        return
    _db().execute(
        "INSERT INTO usage VALUES (?, 1, ?, ?, ?) ON CONFLICT(key_id) DO UPDATE SET "
        "requests = requests + 1, chars = chars + excluded.chars, "
        "audio_sec = audio_sec + excluded.audio_sec, last_used = excluded.last_used",
        (principal.key_id, chars, audio_sec, store.now()),
    )


def flush_usage(force: bool = False) -> None:
    """Совместимость: учёт пишется сразу в SQLite."""
