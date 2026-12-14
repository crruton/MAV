"""Публичный API `/v1` для приложений (ADR-0013).

Озвучка совместима с OpenAI: `POST /v1/audio/speech`. Остальное — голоса,
словарь, ключи — своё. Описание с примерами — `docs/API.md`, схема —
`/docs` и `/openapi.json`.
"""

from __future__ import annotations

import base64
import binascii
import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field

from . import audio, auth, dictionary, engines, models, ssml, voices
from .synthesis import Busy, VoiceNotFound, synthesizer

router = APIRouter(prefix="/v1")

MODEL_IDS = ("mav-tts", "tts-1", "tts-1-hd", "gpt-4o-mini-tts")
Format = Literal["mp3", "opus", "aac", "flac", "wav", "pcm"]
STREAM_FORMATS = ("wav", "pcm", "mp3", "opus")


class SpeechRequest(BaseModel):
    model: str = Field("mav-tts", description="mav-tts; имена моделей OpenAI тоже приняты")
    input: str = Field(min_length=1, description="Текст или SSML <speak>…</speak>")
    voice: str = Field("default", description="id голоса из /v1/voices или имя голоса OpenAI")
    response_format: Format = "mp3"
    speed: float = Field(1.0, ge=0.25, le=4.0, description="Множитель темпа")
    instructions: str | None = Field(None, description="Принимается и не используется")
    stream: bool = Field(False, description="Отдавать по фразам: wav, pcm, mp3, opus")
    settings: dict | None = Field(None, description="Разовые настройки голоса поверх сохранённых")


class VoicePatch(BaseModel):
    name: str | None = Field(None, max_length=60)
    settings: dict | None = Field(None, description="Изменённые поля. null при reset=true — сброс")
    reset: bool = Field(False, description="Сбросить настройки встроенного голоса")


class PresetCreate(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    base_voice: str
    settings: dict | None = None


class DictionaryBody(BaseModel):
    entries: list[dictionary.Entry]


class PhonemizeRequest(BaseModel):
    text: str = Field(min_length=1, max_length=5000)
    voice: str = "default"


# --- ошибки ----------------------------------------------------------------


def _fail(status: int, message: str, code: str = "", headers: dict | None = None):
    detail = {"message": message, "code": code} if code else message
    raise HTTPException(status_code=status, detail=detail, headers=headers)


def _run(call):
    """Перевести ошибки сервиса в ответы HTTP."""
    try:
        return call()
    except VoiceNotFound as exc:
        _fail(404, f"Голос «{exc.args[0]}» не найден. Список — GET /v1/voices.", "voice_not_found")
    except engines.EngineNotReady as exc:
        _fail(409, str(exc), "engine_not_ready")
    except voices.ConsentError as exc:
        _fail(403, str(exc), "consent_required")
    except engines.LicenseConsentError as exc:
        _fail(403, str(exc), "consent_required")
    except models.ModelMissing as exc:
        _fail(409, str(exc), "model_missing")
    except Busy as exc:
        _fail(503, str(exc), "busy", {"Retry-After": str(exc.retry_after)})
    except audio.FormatUnavailable as exc:
        _fail(400, str(exc), "format_unavailable")
    except ssml.SsmlError as exc:
        _fail(400, str(exc), "ssml_invalid")
    except ValueError as exc:
        _fail(400, str(exc), "invalid")


def _settings_patch(data: dict | None) -> dict | None:
    if data is None:
        return None
    if not isinstance(data, dict):
        _fail(422, "settings — объект с полями настроек голоса.", "invalid_settings")
    try:
        voices.merge(None, data)
    except Exception as exc:  # noqa: BLE001 — ошибка проверки полей
        _fail(422, f"Неверные настройки голоса: {exc}", "invalid_settings")
    return data


# --- модели и озвучка ------------------------------------------------------


@router.get("/models")
def list_models(_: auth.Principal = Depends(auth.require("tts"))) -> dict:
    return {
        "object": "list",
        "data": [{"id": m, "object": "model", "owned_by": "mav"} for m in MODEL_IDS],
    }


@router.post(
    "/audio/speech",
    responses={200: {"content": {"audio/mpeg": {}, "audio/wav": {}}, "description": "Аудио"}},
)
def speech(req: SpeechRequest, principal: auth.Principal = Depends(auth.require("tts"))):
    """Озвучить текст. Совместимо с OpenAI `audio.speech.create`."""
    auth.check_chars(principal, req.input)
    auth.check_rate(principal)
    overrides = dict(_settings_patch(req.settings) or {})
    if req.speed != 1.0:
        # Множитель OpenAI применяется поверх темпа голоса.
        base = overrides.get("speed") or _run(lambda: synthesizer.resolve(req.voice)).settings.speed
        overrides["speed"] = max(0.5, min(2.0, base * req.speed))

    if req.stream:
        if req.response_format not in STREAM_FORMATS:
            _fail(400, "Поток — только для wav, pcm, mp3 и opus.", "stream_format")
        voice, rate, chunks = _run(lambda: synthesizer.stream(req.input, req.voice, overrides or None))
        out_rate = audio.PCM_RATE if req.response_format == "pcm" else rate

        def body():
            chars = len(req.input)
            seconds = 0.0
            opus = None
            if req.response_format == "wav":
                yield audio.wav_stream_header(out_rate)
            elif req.response_format == "opus":
                opus = audio.OpusStream(audio.CLONED_MARK if voice.cloned else audio.SYNTHETIC_MARK)
            for sound, chunk_rate in chunks:
                seconds += len(sound) / chunk_rate
                if opus is not None:
                    yield opus.write(sound, chunk_rate)
                elif req.response_format == "mp3":
                    # Кадры MP3 независимы: файлы фраз склеиваются в один поток.
                    yield audio.strip_mp3_info(audio.encode(sound, chunk_rate, "mp3"))
                else:
                    yield audio.pcm16(audio.change_rate(sound, chunk_rate, out_rate))
            if opus is not None:
                yield opus.close()
            auth.record_usage(principal, chars, seconds)

        media = audio.FORMATS[req.response_format][1]
        rate_header = {"mp3": None, "opus": audio.OPUS_RATE}.get(req.response_format, out_rate)
        return StreamingResponse(body(), media_type=media, headers=_headers(voice, None, rate_header))

    data, voice, duration, hit = _run(
        lambda: synthesizer.render_encoded(req.input, req.voice, req.response_format, overrides or None)
    )
    auth.record_usage(principal, len(req.input), duration)
    rate = audio.PCM_RATE if req.response_format in ("pcm", "opus") else None
    headers = _headers(voice, duration, rate)
    headers["X-MAV-Cache"] = "hit" if hit else "miss"
    return Response(data, media_type=audio.FORMATS[req.response_format][1], headers=headers)


def _headers(voice, duration, rate) -> dict:
    headers = {
        "X-MAV-Voice": voice.voice_id.encode("ascii", "ignore").decode(),
        "X-MAV-License": "commercial" if voice.commercial else "non-commercial",
    }
    if duration is not None:
        headers["X-MAV-Duration"] = f"{duration:.3f}"
    if rate:
        headers["X-MAV-Sample-Rate"] = str(rate)
    return headers


@router.post("/phonemize")
def phonemize(req: PhonemizeRequest, _: auth.Principal = Depends(auth.require("tts"))) -> dict:
    """Как движок прочитает текст: нормализация, ударения, фонемы."""
    voice = _run(lambda: synthesizer.resolve(req.voice))
    steps, accent = _run(lambda: synthesizer.plan(req.text, (voice.voice_id, voice.base)))
    return {
        "segments": [v[0] for k, v in steps if k == "say"],
        "phonemes": _run(lambda: synthesizer.phonemes(req.text, req.voice)),
        "accent_applied": accent,
    }


# --- голоса ----------------------------------------------------------------


@router.get("/voices")
def list_voices(_: auth.Principal = Depends(auth.require("tts"))) -> dict:
    return {
        "object": "list",
        "default": synthesizer.default_voice(),
        "data": synthesizer.list_voices(),
        "settings_schema": voices.VoiceSettings.model_json_schema(),
    }


def _find(voice_id: str) -> dict:
    for item in synthesizer.list_voices():
        if item["id"] == voice_id:
            return item
    _fail(404, f"Голос «{voice_id}» не найден.", "voice_not_found")


@router.get("/voices/{voice_id}")
def get_voice(voice_id: str, _: auth.Principal = Depends(auth.require("tts"))) -> dict:
    return _find(voice_id)


@router.patch("/voices/{voice_id}")
def patch_voice(
    voice_id: str, body: VoicePatch, _: auth.Principal = Depends(auth.require("voices"))
) -> dict:
    patch = _settings_patch(body.settings)
    if voices.is_custom(voice_id):
        try:
            _run(lambda: voices.update_profile(
                voices.custom_id(voice_id), name=body.name, patch=patch,
                builtin_ids=synthesizer.builtin_ids(),
            ))
        except KeyError:
            _fail(404, f"Голос «{voice_id}» не найден.", "voice_not_found")
    else:
        if voice_id not in synthesizer.builtin_ids():
            _fail(404, f"Голос «{voice_id}» не найден.", "voice_not_found")
        if body.name:
            _fail(400, "Встроенный голос нельзя переименовать. Создайте пресет.", "invalid")
        _run(lambda: voices.set_builtin_settings(voice_id, None if body.reset else (patch or {})))
    return _find(voice_id)


@router.post("/voices", status_code=201)
def create_preset(body: PresetCreate, _: auth.Principal = Depends(auth.require("voices"))) -> dict:
    """Пресет: встроенный голос со своими настройками."""
    patch = _settings_patch(body.settings)
    profile = _run(lambda: voices.create_preset(
        body.name, body.base_voice, patch, synthesizer.builtin_ids()
    ))
    return _find(f"{voices.CUSTOM_PREFIX}{profile['id']}")


async def _clone_form(request: Request) -> dict:
    """Тело запроса: JSON с audio_base64 или multipart с файлом audio."""
    kind = request.headers.get("content-type", "")
    if kind.startswith("multipart/form-data"):
        form = await request.form()
        upload = form.get("audio") or form.get("file")
        if upload is None or not hasattr(upload, "read"):
            _fail(400, "Нет файла: поле audio.", "invalid")
        data = {k: v for k, v in form.items() if isinstance(v, str)}
        data["raw"] = await upload.read()
        if "settings" in data:
            try:
                data["settings"] = json.loads(data["settings"])
            except json.JSONDecodeError:
                _fail(400, "settings — строка JSON.", "invalid")
        for flag in ("consent_confirmed", "clean"):
            if flag in data:
                data[flag] = str(data[flag]).lower() in ("1", "true", "yes", "on")
        return data
    try:
        data = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        _fail(400, "Ожидается JSON или multipart/form-data.", "invalid")
    if not isinstance(data, dict):
        _fail(400, "Ожидается объект JSON.", "invalid")
    try:
        data["raw"] = base64.b64decode(data.pop("audio_base64", ""), validate=True)
    except (binascii.Error, ValueError, TypeError):
        _fail(400, "Аудио повреждено: audio_base64.", "invalid")
    if not data["raw"]:
        _fail(400, "Нет аудио: audio_base64.", "invalid")
    return data


@router.post("/voices/analyze")
async def analyze_voice(request: Request, _: auth.Principal = Depends(auth.require("voices"))) -> dict:
    """Проверить запись до создания голоса: длительность, шум, перегруз, тон."""
    data = await _clone_form(request)
    return _run(lambda: voices.analyze(data["raw"], clean=data.get("clean", True)))


@router.post("/voices/clone", status_code=201)
async def clone_voice(request: Request, _: auth.Principal = Depends(auth.require("voices"))) -> dict:
    """Свой голос из записи. Нужны consent_confirmed и consent_by (ADR-0007)."""
    data = await _clone_form(request)
    patch = _settings_patch(data.get("settings"))
    profile = _run(lambda: voices.create_clone(
        name=str(data.get("name", "")),
        consent_by=str(data.get("consent_by", "")),
        consent_confirmed=bool(data.get("consent_confirmed", False)),
        raw=data["raw"],
        patch=patch,
        clean=data.get("clean", True) is not False,
    ))
    return _find(f"{voices.CUSTOM_PREFIX}{profile['id']}")


@router.put("/voices/{voice_id}/reference")
async def replace_reference(
    voice_id: str, request: Request, _: auth.Principal = Depends(auth.require("voices"))
) -> dict:
    if not voices.is_custom(voice_id):
        _fail(400, "Запись есть только у своего голоса.", "invalid")
    data = await _clone_form(request)
    try:
        _run(lambda: voices.replace_reference(
            voices.custom_id(voice_id), data["raw"], clean=data.get("clean", True) is not False
        ))
    except KeyError:
        _fail(404, f"Голос «{voice_id}» не найден.", "voice_not_found")
    return _find(voice_id)


@router.delete("/voices/{voice_id}")
def delete_voice(voice_id: str, _: auth.Principal = Depends(auth.require("voices"))) -> dict:
    if not voices.is_custom(voice_id):
        _fail(400, "Встроенный голос не удаляется. Сброс настроек — PATCH с reset=true.", "invalid")
    if not voices.delete_profile(voices.custom_id(voice_id)):
        _fail(404, f"Голос «{voice_id}» не найден.", "voice_not_found")
    return {"ok": True}


# --- модели голосов (загрузка) ---------------------------------------------


@router.get("/voice-models")
def voice_models(_: auth.Principal = Depends(auth.require("tts"))) -> dict:
    return {"data": models.status()}


@router.post("/voice-models/{voice}/download")
def download_voice_model(voice: str, _: auth.Principal = Depends(auth.require("voices"))) -> dict:
    try:
        models.start_download(voice)
    except KeyError:
        _fail(404, "Голос не найден.", "voice_not_found")
    return {"data": models.status()}


# --- движки синтеза --------------------------------------------------------


class ConsentsBody(BaseModel):
    accepted: bool = False
    by: str = Field("", max_length=120, description="Кто принимает условия лицензии")


def _engines_payload() -> list[dict]:
    from . import engines
    from .backends import engine_status

    ready = {item["id"]: item for item in engine_status()}
    out = engines.public_status()
    for item in out:
        status = ready.get(item["id"], {})
        item["ready"] = bool(status.get("ready"))
        item["status_hint"] = status.get("hint", "")
    return out


@router.get("/engines")
def list_engines(_: auth.Principal = Depends(auth.require("tts"))) -> dict:
    return {"data": _engines_payload()}


@router.get("/engines/{engine_id}")
def get_engine(engine_id: str, _: auth.Principal = Depends(auth.require("tts"))) -> dict:
    for item in _engines_payload():
        if item["id"] == engine_id:
            return item
    _fail(404, f"Движок «{engine_id}» не найден.", "engine_not_found")


@router.post("/engines/{engine_id}/consent")
def engine_consent(
    engine_id: str,
    body: ConsentsBody,
    _: auth.Principal = Depends(auth.require("admin")),
) -> dict:
    from . import engines

    try:
        engines.spec(engine_id)
    except ValueError:
        _fail(404, f"Движок «{engine_id}» не найден.", "engine_not_found")
    try:
        record = engines.grant_consent(engine_id, body.by, body.accepted)
    except ValueError as exc:
        _fail(400, str(exc), "invalid_consent")
    return {"consent": record}


@router.post("/engines/{engine_id}/install")
def install_engine(engine_id: str, _: auth.Principal = Depends(auth.require("admin"))) -> dict:
    from . import engines

    try:
        engines.spec(engine_id)
    except ValueError:
        _fail(404, f"Движок «{engine_id}» не найден.", "engine_not_found")
    try:
        state = engines.start_install(engine_id)
    except engines.LicenseConsentError as exc:
        _fail(403, str(exc), "consent_required")
    except ValueError as exc:
        _fail(400, str(exc), "not_installable")
    return {"state": state}


@router.get("/engines/{engine_id}/install")
def engine_install_state(
    engine_id: str, _: auth.Principal = Depends(auth.require("tts"))
) -> dict:
    from . import engines

    try:
        engines.spec(engine_id)
    except ValueError:
        _fail(404, f"Движок «{engine_id}» не найден.", "engine_not_found")
    return {"state": engines.install_state(engine_id)}


# --- словарь ---------------------------------------------------------------


@router.get("/dictionary")
def get_dictionary(_: auth.Principal = Depends(auth.require("tts"))) -> dict:
    return {"entries": [e.model_dump() for e in dictionary.load()]}


@router.put("/dictionary")
def put_dictionary(body: DictionaryBody, _: auth.Principal = Depends(auth.require("voices"))) -> dict:
    entries = _run(lambda: dictionary.save(body.entries))
    return {"entries": [e.model_dump() for e in entries]}


# --- ключи -----------------------------------------------------------------


@router.get("/keys")
def list_keys(_: auth.Principal = Depends(auth.require("admin"))) -> dict:
    return {"data": auth.list_keys()}


@router.post("/keys", status_code=201)
def create_key(body: auth.KeyCreate, _: auth.Principal = Depends(auth.require("admin"))) -> dict:
    """Новый ключ. Значение key показывается один раз."""
    item, secret = auth.create_key(body)
    return {**item, "key": secret}


@router.patch("/keys/{key_id}")
def update_key(
    key_id: str, body: auth.KeyUpdate, _: auth.Principal = Depends(auth.require("admin"))
) -> dict:
    try:
        return auth.update_key(key_id, body)
    except KeyError:
        _fail(404, "Ключ не найден.", "key_not_found")


@router.delete("/keys/{key_id}")
def delete_key(key_id: str, _: auth.Principal = Depends(auth.require("admin"))) -> dict:
    if not auth.delete_key(key_id):
        _fail(404, "Ключ не найден.", "key_not_found")
    return {"ok": True}


@router.get("/me")
def whoami(principal: auth.Principal = Depends(auth.authenticate)) -> dict:
    """Кто вошёл: администратор, локальный пользователь или ключ приложения."""
    return {"kind": principal.kind, "name": principal.name, "scopes": list(principal.scopes)}
