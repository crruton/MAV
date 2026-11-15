"""HTTP-сервер движка.

Движок отдаёт и API, и интерфейс (ADR-0006): один адрес работает в окне
Electron, в браузере на компьютере и на телефоне в той же сети.
"""

from __future__ import annotations

import base64
import binascii
import logging
import secrets
import shutil
import subprocess
import threading
import time
import uuid
from urllib.parse import unquote
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__, models, store
from .backends import available_backends, get_backend, get_cloning_backend
from .backends.base import CLONED_MARK, SYNTHETIC_MARK
from .config import settings
from .text.pipeline import prepare

log = logging.getLogger("mav_engine")

app = FastAPI(title="MAV engine", version=__version__)

MP3_TIMEOUT_SEC = 120

_synth_lock = threading.Lock()


def _synth(impl, segments, req, reference):
    return impl.synth(
        segments=segments, voice=req.voice, speed=req.speed, reference=reference
    )


def require_token(request: Request) -> None:
    """Проверка токена. Выключена, если MAV_TOKEN пуст (только loopback)."""
    expected = settings.token
    if not expected:
        return
    header = request.headers.get("authorization", "")
    # Клиент кодирует ключ процентами: заголовки HTTP не несут кириллицу.
    given = unquote(header[7:]) if header.lower().startswith("bearer ") else ""
    # Тег <audio> и ссылка «Скачать» не умеют отправлять заголовки.
    given = given or request.query_params.get("key", "")
    if not secrets.compare_digest(given.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="Нужен ключ доступа MAV.")


api = APIRouter(dependencies=[Depends(require_token)])


class TtsRequest(BaseModel):
    text: str = Field(min_length=1, max_length=20000)
    voice: str = "sveta"
    speed: float = Field(default=1.0, ge=0.5, le=2.0)
    backend: str | None = None


class TtsResponse(BaseModel):
    id: str
    path: str
    url: str
    duration_sec: float
    sample_rate: int
    backend: str
    voice: str
    voice_name: str
    cloned: bool
    segments: int
    accent_applied: bool
    elapsed_sec: float
    created_at: str


class CloneRequest(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    consent_by: str = Field(default="", max_length=120)
    consent_confirmed: bool = False
    # Запись голоса в base64: WAV, FLAC или OGG.
    audio_base64: str = Field(min_length=1)


def _backend_or_400(name: str | None):
    try:
        return get_backend(name or settings.default_backend)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _mp3_available() -> bool:
    return shutil.which("ffmpeg") is not None


@app.get("/health")
def health() -> dict:
    """Состояние движка. Открыт без токена: по нему клиент узнаёт, нужен ли ключ."""
    backend = get_backend(settings.default_backend)
    cloning = get_cloning_backend(backend)
    return {
        "status": "ok",
        "version": __version__,
        "backend": backend.name,
        "backend_ready": backend.ready(),
        "backends": available_backends(),
        "accent_available": _accent_available(),
        "cloning_available": cloning is not None,
        "cloning_backend": cloning.name if cloning else None,
        "cloning_method": cloning.cloning_method if cloning else None,
        "mp3_available": _mp3_available(),
        "auth_required": bool(settings.token),
        "output_dir": str(settings.output_dir),
    }


@api.get("/voices")
def voices(backend: str | None = None) -> dict:
    impl = _backend_or_400(backend)
    builtin = [
        {"id": v.id, "name": v.name, "gender": v.gender,
         "description": v.description, "custom": False,
         # Голосам piper-ru нужна скачанная модель, остальным — нет.
         "installed": impl.name != "piper-ru" or models.model_dir(v.id) is not None,
         "size_mb": models.CATALOG[v.id].size_mb if impl.name == "piper-ru" else 0,
         "license": models.CATALOG[v.id].license if impl.name == "piper-ru" else "",
         "commercial": models.CATALOG[v.id].commercial if impl.name == "piper-ru" else True}
        for v in impl.voices()
    ]
    custom = [
        {"id": f"{store.CUSTOM_PREFIX}{p['id']}", "name": p["name"], "gender": "",
         "description": "Подстройка под запись", "custom": True,
         "installed": True, "size_mb": 0, "license": "", "commercial": True}
        for p in store.profile_list()
    ]
    return {"backend": impl.name, "voices": builtin + custom}


@api.post("/tts", response_model=TtsResponse)
def tts(req: TtsRequest) -> TtsResponse:
    started = time.perf_counter()
    impl = _backend_or_400(req.backend)

    reference = None
    profile = None
    if req.voice.startswith(store.CUSTOM_PREFIX):
        profile_id = req.voice[len(store.CUSTOM_PREFIX):]
        try:
            profile, reference = store.profile_get(profile_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Голос не найден.") from exc
        except store.ConsentError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        cloning = get_cloning_backend(impl)
        if cloning is None:
            raise HTTPException(
                status_code=501,
                detail=(
                    "Озвучка своим голосом на этом движке недоступна. "
                    "Профиль голоса сохранён."
                ),
            )
        impl = cloning

    if not impl.ready():
        raise HTTPException(
            status_code=503,
            detail=f"Бэкенд «{impl.name}» не готов. {impl.install_hint()}",
        )

    prepared = prepare(req.text)
    if not prepared.segments:
        raise HTTPException(status_code=400, detail="После нормализации текст пуст")

    try:
        # Один синтез за раз: два запроса не делят процессор и память.
        with _synth_lock:
            audio, sample_rate = _synth(impl, prepared.segments, req, reference)
    except models.ModelMissing as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "model_missing", "voice": exc.voice, "message": str(exc)},
        ) from exc
    except NotImplementedError as exc:
        raise HTTPException(status_code=501, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 — движок не должен ронять сервер
        log.exception("Синтез не удался")
        raise HTTPException(status_code=500, detail=f"Синтез не удался: {exc}") from exc
    if not len(audio):
        raise HTTPException(status_code=400, detail="В тексте нечего озвучивать.")

    job_id = uuid.uuid4().hex[:12]
    out_path = settings.output_dir / f"{job_id}.wav"
    impl.write_wav(
        out_path, audio, sample_rate,
        comment=CLONED_MARK if profile else SYNTHETIC_MARK,
    )

    duration = len(audio) / float(sample_rate) if sample_rate else 0.0
    voice_name = profile["name"] if profile else next(
        (v.name for v in impl.voices() if v.id == req.voice), req.voice
    )
    result = TtsResponse(
        id=job_id,
        path=str(out_path),
        url=f"/audio/{job_id}",
        duration_sec=round(duration, 3),
        sample_rate=sample_rate,
        backend=impl.name,
        voice=req.voice,
        voice_name=voice_name,
        cloned=profile is not None,
        segments=len(prepared.segments),
        accent_applied=prepared.accent_applied,
        elapsed_sec=round(time.perf_counter() - started, 3),
        created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )

    entry = result.model_dump(exclude={"path"})
    entry["text"] = req.text
    entry["speed"] = req.speed
    store.history_add(entry)
    if profile:
        store.journal_add(
            "clone_synthesis",
            voice_id=profile["id"],
            name=profile["name"],
            audio_id=job_id,
            text_chars=len(req.text),
        )
    return result


@api.post("/prepare")
def prepare_only(req: TtsRequest) -> dict:
    """Показать, что движок сделал с текстом. Нужно для отладки ударений."""
    prepared = prepare(req.text)
    return {
        "normalized": prepared.normalized,
        "accented": prepared.accented,
        "segments": prepared.segments,
        "accent_applied": prepared.accent_applied,
    }


@api.get("/audio/{item_id}")
def audio(item_id: str, format: str = "wav", download: bool = False):
    path = store.audio_path(item_id)
    if path is None:
        raise HTTPException(status_code=404, detail="Запись не найдена.")

    media = "audio/wav"
    if format == "mp3":
        path = _to_mp3(path)
        media = "audio/mpeg"
    elif format != "wav":
        raise HTTPException(status_code=400, detail="Формат: wav или mp3.")

    name = f"mav-{item_id}.{format}"
    return FileResponse(path, media_type=media, filename=name if download else None)


def _to_mp3(wav_path):
    """Перекодировать через ffmpeg. Результат кэшируется рядом с WAV."""
    mp3_path = wav_path.with_suffix(".mp3")
    if mp3_path.is_file():
        return mp3_path
    if not _mp3_available():
        raise HTTPException(status_code=501, detail="MP3 недоступен: нет ffmpeg.")
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav_path),
             "-codec:a", "libmp3lame", "-qscale:a", "3",
             "-metadata", "comment=Synthetic speech. Generated by MAV.",
             str(mp3_path)],
            check=True, timeout=MP3_TIMEOUT_SEC, capture_output=True,
        )
    except (subprocess.SubprocessError, OSError) as exc:
        mp3_path.unlink(missing_ok=True)
        raise HTTPException(status_code=500, detail="ffmpeg не смог сделать MP3.") from exc
    return mp3_path


@api.get("/models")
def models_status() -> dict:
    """Состояние моделей голосов: установлена, качается, ошибка."""
    return {"models": models.status()}


@api.post("/models/{voice}/download")
def models_download(voice: str) -> dict:
    try:
        models.start_download(voice)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Голос не найден.") from exc
    return {"models": models.status()}


@api.get("/history")
def history() -> dict:
    return {"items": store.history_list()}


@api.delete("/history/{item_id}")
def history_delete(item_id: str) -> dict:
    if not store.history_delete(item_id):
        raise HTTPException(status_code=404, detail="Запись не найдена.")
    return {"ok": True}


@api.get("/voices/custom")
def custom_voices() -> dict:
    return {"voices": store.profile_list()}


@api.post("/voices/custom")
def custom_voice_create(req: CloneRequest) -> dict:
    """Создать профиль голоса. Согласие проверяет движок, а не интерфейс."""
    try:
        raw = base64.b64decode(req.audio_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=400, detail="Аудио повреждено.") from exc
    try:
        profile = store.profile_create(
            name=req.name,
            consent_by=req.consent_by,
            consent_confirmed=req.consent_confirmed,
            audio=raw,
        )
    except store.ConsentError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return profile


@api.delete("/voices/custom/{profile_id}")
def custom_voice_delete(profile_id: str) -> dict:
    if not store.profile_delete(profile_id):
        raise HTTPException(status_code=404, detail="Голос не найден.")
    return {"ok": True}


@api.get("/journal")
def journal() -> dict:
    return {"items": store.journal_list()}


def _accent_available() -> bool:
    try:
        import ruaccent  # noqa: F401
    except Exception:  # noqa: BLE001
        return False
    return True


@app.get("/info")
def info() -> dict:
    return {"name": "MAV engine", "version": __version__, "docs": "/docs"}


app.include_router(api)

# Интерфейс монтируется последним: маршруты API имеют приоритет.
if settings.web_dir is not None:
    app.mount("/", StaticFiles(directory=str(settings.web_dir), html=True), name="web")


def run() -> None:
    """Запуск для отладки: python -m mav_engine.app"""
    import uvicorn

    uvicorn.run(app, host=settings.host, port=settings.port)


if __name__ == "__main__":
    run()
