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


def _int(name: str, default: int, low: int, high: int) -> int:
    try:
        value = int(os.environ.get(name, default))
    except ValueError:
        value = default
    return max(low, min(high, value))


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
    # Голос по умолчанию и для имён голосов OpenAI. Пусто — первый в каталоге.
    default_voice: str = field(default_factory=lambda: os.environ.get("MAV_DEFAULT_VOICE", ""))
    # Параллельный синтез и очередь (ADR-0013).
    workers: int = field(default_factory=lambda: _int("MAV_WORKERS", 1, 1, 16))
    queue_limit: int = field(default_factory=lambda: _int("MAV_QUEUE_LIMIT", 32, 0, 10000))
    queue_timeout: float = field(default_factory=lambda: float(_int("MAV_QUEUE_TIMEOUT", 120, 1, 3600)))
    max_chars: int = field(default_factory=lambda: _int("MAV_MAX_CHARS", 20000, 100, 200000))
    cache_mb: int = field(default_factory=lambda: _int("MAV_CACHE_MB", 256, 0, 100000))
    retention_days: int = field(default_factory=lambda: _int("MAV_RETENTION_DAYS", 0, 0, 3650))
    preload: bool = field(default_factory=lambda: os.environ.get("MAV_PRELOAD", "1") != "0")
    cors_origins: tuple[str, ...] = field(
        default_factory=lambda: tuple(
            o.strip() for o in os.environ.get("MAV_CORS_ORIGINS", "").split(",") if o.strip()
        )
    )
    metrics_public: bool = field(
        default_factory=lambda: os.environ.get("MAV_METRICS_PUBLIC", "0") == "1"
    )
    log_format: str = field(default_factory=lambda: os.environ.get("MAV_LOG_FORMAT", "json"))
    # Внешний TTS-сервис, совместимый с OpenAI /v1/audio/speech (ADR-0017).
    # Нужен, когда тяжёлую модель нельзя поставить рядом с движком.
    external_url: str = field(default_factory=lambda: os.environ.get("MAV_EXTERNAL_URL", "").rstrip("/"))
    external_model: str = field(default_factory=lambda: os.environ.get("MAV_EXTERNAL_MODEL", "tts-1"))
    external_voices: tuple[str, ...] = field(
        default_factory=lambda: tuple(
            v.strip() for v in os.environ.get("MAV_EXTERNAL_VOICES", "default").split(",") if v.strip()
        )
    )
    external_key: str = field(default_factory=lambda: os.environ.get("MAV_EXTERNAL_KEY", ""))
    external_timeout: int = field(
        default_factory=lambda: _int("MAV_EXTERNAL_TIMEOUT", 120, 5, 1800)
    )
    # Воркер тяжёлого движка (ADR-0018): запуск и генерация.
    worker_start_timeout: int = field(
        default_factory=lambda: _int("MAV_WORKER_START_TIMEOUT", 180, 30, 1800)
    )
    worker_timeout: int = field(
        default_factory=lambda: _int("MAV_WORKER_TIMEOUT", 1800, 30, 7200)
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
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"

    @property
    def journal_path(self) -> Path:
        return self.data_dir / "clone-journal.jsonl"

    @property
    def engines_dir(self) -> Path:
        return self.data_dir / "engines"

    @property
    def engine_state_path(self) -> Path:
        return self.engines_dir / "state.json"

    @property
    def consent_path(self) -> Path:
        return self.data_dir / "noncommercial-consent.json"

    @property
    def hf_dir(self) -> Path:
        return self.data_dir / "hf"

    def __post_init__(self) -> None:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.voices_dir.mkdir(parents=True, exist_ok=True)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.model_dir.mkdir(parents=True, exist_ok=True)
        self.engines_dir.mkdir(parents=True, exist_ok=True)
        self.hf_dir.mkdir(parents=True, exist_ok=True)
        # Веса тяжёлых движков качаются в папку данных, а не в профиль целиком.
        # Переменную нужно задать до импорта transformers/huggingface_hub.
        os.environ.setdefault("HF_HOME", str(self.hf_dir))
        os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")


settings = Settings()
