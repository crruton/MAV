"""HTTP-сервер движка.

Эндпоинты намеренно простые: Electron вызывает их через fetch.
Все ответы — JSON, кроме /tts, который возвращает путь к WAV-файлу.
"""

from __future__ import annotations

import logging
import time
import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import __version__
from .backends import available_backends, get_backend
from .config import settings
from .text.pipeline import prepare

log = logging.getLogger("mav_engine")

app = FastAPI(title="MAV engine", version=__version__)


class TtsRequest(BaseModel):
    text: str = Field(min_length=1, max_length=20000)
    voice: str = "sveta"
    speed: float = Field(default=1.0, ge=0.5, le=2.0)
    backend: str | None = None


class TtsResponse(BaseModel):
    id: str
    path: str
    duration_sec: float
    sample_rate: int
    backend: str
    voice: str
    segments: int
    accent_applied: bool
    elapsed_sec: float


@app.get("/health")
def health() -> dict:
    backend = get_backend(settings.default_backend)
    return {
        "status": "ok",
        "version": __version__,
        "backend": backend.name,
        "backend_ready": backend.ready(),
        "backends": available_backends(),
        "accent_available": _accent_available(),
        "output_dir": str(settings.output_dir),
    }


@app.get("/voices")
def voices(backend: str | None = None) -> dict:
    try:
        impl = get_backend(backend or settings.default_backend)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"backend": impl.name, "voices": impl.voices()}


@app.post("/tts", response_model=TtsResponse)
def tts(req: TtsRequest) -> TtsResponse:
    started = time.perf_counter()
    try:
        impl = get_backend(req.backend or settings.default_backend)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if not impl.ready():
        raise HTTPException(
            status_code=503,
            detail=(
                f"Бэкенд «{impl.name}» не готов. "
                f"{impl.install_hint()}"
            ),
        )

    prepared = prepare(req.text)
    if not prepared.segments:
        raise HTTPException(status_code=400, detail="После нормализации текст пуст")

    try:
        audio, sample_rate = impl.synth(
            segments=prepared.segments,
            voice=req.voice,
            speed=req.speed,
        )
    except NotImplementedError as exc:
        raise HTTPException(status_code=501, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 — движок не должен ронять сервер
        log.exception("Синтез не удался")
        raise HTTPException(status_code=500, detail=f"Синтез не удался: {exc}") from exc

    job_id = uuid.uuid4().hex[:12]
    out_path = settings.output_dir / f"{job_id}.wav"
    impl.write_wav(out_path, audio, sample_rate)

    duration = len(audio) / float(sample_rate) if sample_rate else 0.0

    return TtsResponse(
        id=job_id,
        path=str(out_path),
        duration_sec=round(duration, 3),
        sample_rate=sample_rate,
        backend=impl.name,
        voice=req.voice,
        segments=len(prepared.segments),
        accent_applied=prepared.accent_applied,
        elapsed_sec=round(time.perf_counter() - started, 3),
    )


@app.post("/prepare")
def prepare_only(req: TtsRequest) -> JSONResponse:
    """Показать, что движок сделал с текстом. Нужно для отладки ударений."""
    prepared = prepare(req.text)
    return JSONResponse(
        {
            "normalized": prepared.normalized,
            "accented": prepared.accented,
            "segments": prepared.segments,
            "accent_applied": prepared.accent_applied,
        }
    )


def _accent_available() -> bool:
    try:
        import ruaccent  # noqa: F401
    except Exception:  # noqa: BLE001
        return False
    return True


@app.get("/")
def root() -> dict:
    return {"name": "MAV engine", "version": __version__, "docs": "/docs"}


def run() -> None:
    """Запуск для отладки: python -m mav_engine.app"""
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=settings.port)


if __name__ == "__main__":
    run()
