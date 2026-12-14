"""HTTP-сервер движка.

Движок отдаёт интерфейс, внутренний API интерфейса и публичный API `/v1`
с одного адреса (ADR-0006, ADR-0013).
"""

from __future__ import annotations

import json
import logging
import re
import sys
import threading
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__, api_v1, audio, auth, config, metrics, store
from .backends import available_backends
from .config import settings
from .synthesis import synthesizer
from .text import accent as accent_mod

log = logging.getLogger("mav_engine")
access = logging.getLogger("mav_engine.access")

@asynccontextmanager
async def lifespan(_app):
    startup()
    yield
    shutdown()


app = FastAPI(
    lifespan=lifespan,
    title="MAV — русский синтез речи",
    version=__version__,
    description="Локальный сервис TTS. Публичный API — /v1. Руководство — docs/API.md.",
)

admin = auth.require("admin")
_REQUEST_ID = re.compile(r"^[\w.-]{1,64}$")
_started = time.time()
_warm = threading.Event()


# --- журнал и метрики запросов ---------------------------------------------


class _JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        data = {
            "ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "msg": record.getMessage(),
        }
        data.update(getattr(record, "fields", {}))
        if record.exc_info:
            data["error"] = self.formatException(record.exc_info)
        return json.dumps(data, ensure_ascii=False)


def setup_logging() -> None:
    handler = logging.StreamHandler(sys.stderr)
    if settings.log_format == "json":
        handler.setFormatter(_JsonFormatter())
    root = logging.getLogger("mav_engine")
    root.handlers[:] = [handler]
    root.setLevel(logging.INFO)
    root.propagate = False


def _route(request: Request) -> str:
    """Шаблон маршрута для метрик: без id в пути."""
    route = request.scope.get("route")
    return getattr(route, "path", "static") if route else "other"


@app.middleware("http")
async def observe(request: Request, call_next):
    given = request.headers.get("x-request-id", "")
    request_id = given if _REQUEST_ID.match(given) else uuid.uuid4().hex[:16]
    request.state.request_id = request_id
    started = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        response.headers["X-Request-ID"] = request_id
        return response
    finally:
        elapsed = time.perf_counter() - started
        route = _route(request)
        if route != "static":
            metrics.inc("mav_requests_total", route=route, method=request.method, status=status)
            metrics.observe("mav_request_seconds", elapsed, route=route)
            principal = getattr(request.state, "principal", None)
            # В журнал не попадает строка запроса: в ней бывает ключ.
            access.info(
                "request",
                extra={"fields": {
                    "request_id": request_id,
                    "method": request.method,
                    "path": request.url.path,
                    "status": status,
                    "ms": round(elapsed * 1000, 1),
                    "client": principal.name if principal else "",
                }},
            )


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    """Ошибки в формате OpenAI плюс detail для старых клиентов."""
    detail = exc.detail
    message = detail.get("message") if isinstance(detail, dict) else str(detail)
    code = detail.get("code", "") if isinstance(detail, dict) else ""
    body = {
        "detail": detail,
        "error": {
            "message": message,
            "type": "invalid_request_error" if exc.status_code < 500 else "server_error",
            "code": code or None,
            "request_id": getattr(request.state, "request_id", None),
        },
    }
    return JSONResponse(body, status_code=exc.status_code, headers=exc.headers)


if settings.cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "X-API-Key", "X-Request-ID"],
        expose_headers=["X-Request-ID", "X-MAV-Duration", "X-MAV-Voice", "X-MAV-Cache"],
    )


# --- состояние -------------------------------------------------------------


@app.get("/health")
def health() -> dict:
    """Живость. Открыт без ключа: по нему клиент узнаёт, нужен ли ключ."""
    backend = synthesizer.backend
    return {
        "status": "ok",
        "version": __version__,
        "backend": backend.name,
        "backend_ready": backend.ready(),
        "backends": available_backends(),
        "default_voice": synthesizer.default_voice(),
        "accent_available": accent_mod.available(),
        "cloning_available": backend.supports_cloning,
        "cloning_method": backend.cloning_method if backend.supports_cloning else None,
        "formats": audio.available_formats(),
        "mp3_available": True,
        "auth_required": bool(config.settings.token),
        "workers": settings.workers,
        "uptime_sec": round(time.time() - _started),
    }


@app.get("/ready")
def ready():
    """Готовность: модель голоса по умолчанию есть и загружена."""
    voice = synthesizer.default_voice()
    backend = synthesizer.backend_for(voice)
    problems = []
    if not backend.ready():
        problems.append(backend.install_hint())
    elif not backend.installed(voice):
        problems.append(f"Голос «{voice}» не скачан.")
    elif settings.preload and not _warm.is_set():
        problems.append("Модель загружается.")
    if problems:
        return JSONResponse({"status": "not_ready", "problems": problems}, status_code=503)
    return {"status": "ready", "voice": voice}


@app.get("/metrics", response_class=PlainTextResponse)
def prometheus(request: Request) -> str:
    if not settings.metrics_public:
        admin(request)
    return metrics.render()


@app.get("/info")
def info() -> dict:
    return {"name": "MAV", "version": __version__, "docs": "/docs", "api": "/v1"}


def startup() -> None:
    setup_logging()

    def warm() -> None:
        try:
            voice = synthesizer.default_voice()
            backend = synthesizer.backend_for(voice)
            if backend.installed(voice):
                backend.preload(voice)
                synthesizer.base_f0(voice)
        except Exception:  # noqa: BLE001 — прогрев не должен ронять сервис
            log.exception("Прогрев не удался")
        finally:
            _warm.set()

    if settings.preload:
        threading.Thread(target=warm, daemon=True).start()
    else:
        _warm.set()
    if settings.retention_days:
        threading.Thread(target=_retention_loop, daemon=True).start()


def _retention_loop() -> None:
    while True:
        try:
            removed = store.prune_older_than(settings.retention_days)
            if removed:
                log.info("Удалено старых озвучек: %s", removed)
        except Exception:  # noqa: BLE001
            log.exception("Очистка не удалась")
        time.sleep(3600)


def shutdown() -> None:
    auth.flush_usage(force=True)


# --- внутренний API интерфейса ---------------------------------------------


class TtsRequest(BaseModel):
    text: str = Field(min_length=1)
    voice: str = "default"
    speed: float = Field(default=1.0, ge=0.5, le=2.0, description="Множитель темпа голоса")
    backend: str | None = None


def _ui_render(req: TtsRequest):
    overrides = None
    if req.speed != 1.0:
        base = api_v1._run(lambda: synthesizer.resolve(req.voice)).settings.speed
        overrides = {"speed": max(0.5, min(2.0, base * req.speed))}
    return api_v1._run(lambda: synthesizer.render(req.text, req.voice, overrides))


@app.post("/tts")
def tts(req: TtsRequest, principal: auth.Principal = Depends(admin)) -> dict:
    """Озвучка из интерфейса: результат попадает в историю."""
    auth.check_chars(principal, req.text)
    if req.backend and req.backend != synthesizer.backend.name:
        if req.backend not in available_backends():
            raise HTTPException(status_code=400, detail=f"Неизвестный бэкенд «{req.backend}».")
    result = _ui_render(req)
    job_id = uuid.uuid4().hex[:12]
    out_path = settings.output_dir / f"{job_id}.wav"
    out_path.write_bytes(audio.encode(
        result.audio, result.rate, "wav",
        comment=audio.CLONED_MARK if result.voice.cloned else audio.SYNTHETIC_MARK,
    ))
    voice = result.voice
    entry = {
        "id": job_id,
        "url": f"/audio/{job_id}",
        "duration_sec": round(result.duration_sec, 3),
        "sample_rate": result.rate,
        "backend": synthesizer.backend_for(voice.base).name,
        "voice": voice.voice_id,
        "voice_name": voice.name,
        "base_voice": voice.base,
        "cloned": voice.cloned,
        "license": voice.license,
        "commercial": voice.commercial,
        "segments": result.segments,
        "accent_applied": result.accent_applied,
        "elapsed_sec": round(result.elapsed_sec, 3),
        "created_at": store.now(),
        "text": req.text,
        "speed": req.speed,
    }
    store.history_add(entry)
    if voice.cloned:
        store.journal_add(
            "clone_synthesis", voice_id=voice.extra.get("profile_id", ""), name=voice.name,
            audio_id=job_id, text_chars=len(req.text),
        )
    return {**entry, "path": str(out_path)}


@app.post("/prepare")
def prepare_only(req: TtsRequest, _: auth.Principal = Depends(admin)) -> dict:
    """Что движок сделал с текстом: фразы и фонемы."""
    from . import stress
    from .text.pipeline import prepare

    try:
        voice = synthesizer.resolve(req.voice)
        ids = (voice.voice_id, voice.base)
    except Exception:  # noqa: BLE001 — показ подготовки без голоса тоже полезен
        ids = ()
    prepared = prepare(req.text, voices=ids)
    try:
        phonemes = synthesizer.phonemes(req.text, req.voice)
    except Exception:  # noqa: BLE001 — фонемы для показа необязательны
        phonemes = []
    return {
        "normalized": stress.to_plus(prepared.normalized),
        "accented": stress.to_plus(prepared.accented),
        "segments": [stress.to_plus(s) for s in prepared.segments],
        "phonemes": phonemes,
        "accent_applied": prepared.accent_applied,
    }


@app.get("/audio/{item_id}")
def audio_file(item_id: str, format: str = "wav", download: bool = False, _=Depends(admin)):
    path = store.audio_path(item_id)
    if path is None:
        raise HTTPException(status_code=404, detail="Запись не найдена.")
    if format not in audio.FORMATS or format == "pcm":
        raise HTTPException(status_code=400, detail="Формат: wav, mp3, flac, opus, aac.")
    name = f"mav-{item_id}.{audio.FORMATS[format][0]}"
    if format != "wav":
        cached = path.with_suffix(f".{audio.FORMATS[format][0]}")
        if not cached.is_file():
            import soundfile as sf

            sound, rate = sf.read(str(path), dtype="float32")
            cached.write_bytes(api_v1._run(lambda: audio.encode(sound, rate, format)))
        path = cached
    return FileResponse(path, media_type=audio.FORMATS[format][1], filename=name if download else None)


@app.get("/history")
def history(_=Depends(admin)) -> dict:
    return {"items": store.history_list()}


@app.delete("/history/{item_id}")
def history_delete(item_id: str, _=Depends(admin)) -> dict:
    if not store.history_delete(item_id):
        raise HTTPException(status_code=404, detail="Запись не найдена.")
    return {"ok": True}


@app.get("/journal")
def journal(_=Depends(admin)) -> dict:
    return {"items": store.journal_list()}


app.include_router(api_v1.router)

# Интерфейс монтируется последним: маршруты API имеют приоритет.
if settings.web_dir is not None:
    app.mount("/", StaticFiles(directory=str(settings.web_dir), html=True), name="web")


def run() -> None:
    """Запуск для отладки: python -m mav_engine.app"""
    import uvicorn

    uvicorn.run(app, host=settings.host, port=settings.port)


if __name__ == "__main__":
    run()
