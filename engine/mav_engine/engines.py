"""Каталог движков синтеза и необязательная установка.

Один движок — один бэкенд. Лёгкий `piper-ru` входит в сборку. Остальные
ставятся по кнопке и не увеличивают установщик (ADR-0016). Веса с лицензией
CC BY-NC в поставку не входят: пользователь принимает условия и скачивает их
сам (ADR-0017).

Модуль не импортирует тяжёлые библиотеки: только описание, установка и
проверка согласия.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from typing import Literal

from .config import settings

log = logging.getLogger("mav_engine.engines")

Kind = Literal["bundled", "optional", "external", "unverified"]


@dataclass(frozen=True)
class VoiceSpec:
    id: str
    name: str
    gender: str = ""
    description: str = ""


@dataclass(frozen=True)
class EngineSpec:
    id: str
    title: str
    summary: str
    kind: Kind
    code_license: str
    weights_license: str
    # Разрешено ли коммерческое использование весов.
    commercial: bool
    device: str
    # pip-пакет для установки по кнопке. Пусто — установка вручную.
    package: str = ""
    # Полный список пакетов, если одного мало.
    pip_packages: tuple[str, ...] = ()
    extra: str = ""
    pip_args: tuple[str, ...] = ()
    size_mb: int = 0
    # Модуль для проверки установки: import qwen_tts и т. п.
    import_name: str = ""
    # Частота звука движка. Нужна для паузы между фразами.
    sample_rate: int = 24000
    # Префикс id голоса: qwen3:Vivian. У piper префикса нет.
    prefix: str = ""
    voices: tuple[VoiceSpec, ...] = ()
    languages: tuple[str, ...] = ("ru",)
    cloning: bool = False
    # Нужна ли запись голоса как образец.
    reference: bool = False
    urls: tuple[str, ...] = ()
    notes: str = ""
    requires_python: str = ">=3.10,<3.13"


def _v(id: str, name: str, gender: str = "", description: str = "") -> VoiceSpec:
    return VoiceSpec(id, name, gender, description)


CATALOG: dict[str, EngineSpec] = {
    "piper-ru": EngineSpec(
        id="piper-ru",
        title="Piper (русские голоса)",
        summary="Лёгкий движок по умолчанию: VITS через piper-tts и onnxruntime, без torch.",
        kind="bundled",
        code_license="MIT (piper-tts — GPL-3.0)",
        weights_license="CC0 / по голосу",
        commercial=True,
        device="cpu",
        size_mb=64,
        notes="Голоса и лицензии — в models.py. Ирина и Руслан не для коммерции.",
        urls=("https://github.com/OHF-Voice/piper1-gpl", "https://github.com/k2-fsa/sherpa-onnx"),
    ),
    "qwen3-tts": EngineSpec(
        id="qwen3-tts",
        title="Qwen3-TTS 0.6B",
        summary="Многоязычная модель Alibaba Cloud. Русский поддержан, интонация средняя.",
        kind="optional",
        code_license="Apache-2.0",
        weights_license="Apache-2.0",
        commercial=True,
        device="cpu (медленно) / gpu",
        package="qwen-tts>=0.1.1",
        extra="qwen",
        size_mb=2600,
        import_name="qwen_tts",
        prefix="qwen3",
        voices=(
            _v("Vivian", "Vivian", "female", "Яркий женский, китайский"),
            _v("Serena", "Serena", "female", "Мягкий женский, китайский"),
            _v("Uncle_Fu", "Uncle Fu", "male", "Низкий мужской, китайский"),
            _v("Dylan", "Dylan", "male", "Молодой мужской, пекинский"),
            _v("Eric", "Eric", "male", "Живой мужской, сычуаньский"),
            _v("Ryan", "Ryan", "male", "Ритмичный мужской, английский"),
            _v("Aiden", "Aiden", "male", "Светлый мужской, английский"),
            _v("Ono_Anna", "Ono Anna", "female", "Игривый женский, японский"),
            _v("Sohee", "Sohee", "female", "Тёплый женский, корейский"),
        ),
        notes="Первый синтез скачивает веса (~2.5 ГБ). На 8 ГБ ОЗУ возможна нехватка памяти.",
        urls=("https://github.com/QwenLM/Qwen3-TTS", "https://huggingface.co/Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice"),
    ),
    "silero": EngineSpec(
        id="silero",
        title="Silero TTS v5.6",
        summary="Практичный русский движок: пять голосов, без GPU, хорошие ударения.",
        kind="optional",
        code_license="CC BY-NC 4.0",
        weights_license="CC BY-NC 4.0",
        commercial=False,
        device="cpu",
        package="silero",
        extra="silero",
        size_mb=145,
        import_name="silero",
        sample_rate=48000,
        prefix="silero",
        voices=(
            _v("aidar", "Айдар", "male", "Мужской"),
            _v("eugene", "Евгений", "male", "Мужской"),
            _v("baya", "Бая", "female", "Женский"),
            _v("kseniya", "Ксения", "female", "Женский"),
            _v("xenia", "Ксения (вторая)", "female", "Женский"),
        ),
        notes="Веса только для личного использования. Нужно согласие (ADR-0017).",
        urls=("https://github.com/snakers4/silero-models", "https://pytorch.org/hub/snakers4_silero-models_tts/"),
    ),
    "f5-tts": EngineSpec(
        id="f5-tts",
        title="F5-TTS (русский чекпойнт)",
        summary="Выразительный синтез и клонирование по образцу. Нужен GPU, на CPU очень медленно.",
        kind="optional",
        code_license="MIT",
        weights_license="CC BY-NC 4.0",
        commercial=False,
        device="gpu (cpu — минуты на фразу)",
        package="f5-tts",
        extra="f5",
        size_mb=1600,
        import_name="f5_tts",
        prefix="f5",
        voices=(_v("default", "Русский голос", "", "Клонирование по записи"),),
        cloning=True,
        reference=True,
        notes="Русский чекпойнт Misha24-10/F5-TTS_RUSSIAN. Только личное использование.",
        urls=("https://github.com/SWivid/F5-TTS", "https://huggingface.co/Misha24-10/F5-TTS_RUSSIAN"),
    ),
    "chatterbox": EngineSpec(
        id="chatterbox",
        title="Chatterbox Multilingual V3",
        summary="23 языка, клонирование и эмоции. Русский поддержан пакетом V3.",
        kind="optional",
        code_license="MIT",
        weights_license="MIT",
        commercial=True,
        device="cpu (медленно) / gpu",
        package="chatterbox-tts>=0.1.4",
        extra="chatterbox",
        size_mb=3200,
        import_name="chatterbox",
        prefix="chatterbox",
        voices=(_v("default", "Многоязычный голос", "", "Клонирование по записи"),),
        cloning=True,
        reference=True,
        notes="С августа 2026 проект заморожен, но код и веса остаются под MIT.",
        urls=("https://github.com/resemble-ai/chatterbox", "https://huggingface.co/ResembleAI/chatterbox"),
    ),
    "cosyvoice3": EngineSpec(
        id="cosyvoice3",
        title="CosyVoice 3 0.5B",
        summary="Клонирование между языками и управление эмоциями. Apache-2.0.",
        kind="optional",
        code_license="Apache-2.0",
        weights_license="Apache-2.0",
        commercial=True,
        device="cpu / gpu",
        package="",
        extra="cosyvoice",
        size_mb=2200,
        prefix="cosyvoice3",
        voices=(_v("default", "Голос CosyVoice", "", "Клонирование по записи"),),
        cloning=True,
        reference=True,
        notes="Ставится из репозитория FunAudioLLM/CosyVoice; пакета PyPI нет. Нужны запись-образец и её текст. Инструкция — docs/ENGINES.md.",
        urls=("https://github.com/FunAudioLLM/CosyVoice", "https://huggingface.co/FunAudioLLM/Fun-CosyVoice3-0.5B-2512"),
    ),
    "omnivoice": EngineSpec(
        id="omnivoice",
        title="OmniVoice",
        summary="600+ языков, клонирование по записи. Нужен GPU: CPU не документирован.",
        kind="optional",
        code_license="Apache-2.0",
        weights_license="CC BY-NC 4.0",
        commercial=False,
        device="gpu",
        package="omnivoice>=0.2.1",
        extra="omnivoice",
        size_mb=3300,
        import_name="omnivoice",
        prefix="omnivoice",
        voices=(_v("default", "Голос OmniVoice", "", "Клонирование по записи"),),
        cloning=True,
        reference=True,
        notes="Веса только для личного использования. Нужно согласие (ADR-0017).",
        urls=("https://github.com/k2-fsa/OmniVoice", "https://huggingface.co/k2-fsa/OmniVoice"),
    ),
    "moss-tts": EngineSpec(
        id="moss-tts",
        title="MOSS-TTS-Nano 0.1B",
        summary="Крошечная многоязычная модель: 20 языков, русский, работает на CPU.",
        kind="optional",
        code_license="Apache-2.0",
        weights_license="Apache-2.0",
        commercial=True,
        device="cpu",
        package="",
        extra="moss",
        size_mb=710,
        prefix="moss",
        voices=(_v("default", "Голос MOSS", "", "Клонирование по записи"),),
        cloning=True,
        reference=True,
        notes="PyPI-пакета нет: клонируйте OpenMOSS/MOSS-TTS-Nano и выполните pip install -e . Нужны запись-образец и её текст. Инструкция — docs/ENGINES.md.",
        urls=("https://github.com/OpenMOSS/MOSS-TTS-Nano", "https://huggingface.co/OpenMOSS-Team/MOSS-TTS-Nano-100M"),
    ),
    "espeech": EngineSpec(
        id="espeech",
        title="ESpeech-TTS 1 RL-V2",
        summary="Русский файнтюн F5-TTS: живая интонация и клонирование. Веса Apache-2.0.",
        kind="optional",
        code_license="MIT",
        weights_license="Apache-2.0",
        commercial=True,
        device="gpu (cpu — очень медленно)",
        package="f5-tts",
        extra="f5",
        size_mb=2700,
        import_name="f5_tts",
        prefix="espeech",
        voices=(_v("default", "Русский голос", "", "Клонирование по записи"),),
        cloning=True,
        reference=True,
        notes="Чекпойнт ESpeech/ESpeech-TTS-1_RL-V2, движок f5-tts.",
        urls=("https://huggingface.co/ESpeech/ESpeech-TTS-1_RL-V2", "https://github.com/SWivid/F5-TTS"),
    ),
    "ogg-tts": EngineSpec(
        id="ogg-tts",
        title="OGG TTS 0.75B",
        summary="Свежая модель с русским языком и клонированием. Нужен GPU.",
        kind="optional",
        code_license="Apache-2.0",
        weights_license="Fish Audio Community License (research)",
        commercial=False,
        device="gpu",
        package="",
        extra="ogg",
        size_mb=3000,
        sample_rate=44100,
        prefix="ogg",
        voices=(_v("default", "Голос OGG", "", "Клонирование по записи"),),
        cloning=True,
        reference=True,
        notes="Клонируйте FashionFlora/ogg-tts; нужен GPU (CUDA). Веса ограничены research-лицензией. Инструкция — docs/ENGINES.md.",
        urls=("https://github.com/FashionFlora/ogg-tts", "https://huggingface.co/FashionFlora/ogg-tts"),
    ),
    "voxtral": EngineSpec(
        id="voxtral",
        title="Voxtral TTS",
        summary="Открытые веса Mistral 4B. Русского языка нет, нужен GPU 16 ГБ.",
        kind="external",
        code_license="Apache-2.0",
        weights_license="CC BY-NC 4.0",
        commercial=False,
        device="gpu 16 ГБ",
        package="",
        extra="voxtral",
        size_mb=0,
        prefix="voxtral",
        voices=(_v("default", "Голос Voxtral"),),
        notes="Локально не включается: русского нет. Подключите vllm-omni как внешний сервис.",
        urls=("https://huggingface.co/mistralai/Voxtral-4B-TTS-2603", "https://mistral.ai/news/voxtral-tts/"),
    ),
    "external": EngineSpec(
        id="external",
        title="Внешний TTS-сервис",
        summary="Любой сервис с OpenAI-совместимым /v1/audio/speech: Qwen, CosyVoice, Voxtral и другие.",
        kind="external",
        code_license="по сервису",
        weights_license="по сервису",
        commercial=True,
        device="по сервису",
        prefix="external",
        voices=(),
        notes="Адрес и ключ — MAV_EXTERNAL_URL, MAV_EXTERNAL_KEY, MAV_EXTERNAL_MODEL.",
        urls=("https://platform.openai.com/docs/api-reference/audio/createSpeech",),
    ),
}

DEFAULT_ENGINE = "piper-ru"


class LicenseConsentError(ValueError):
    """Веса некоммерческие, а согласия пользователя нет."""


class EngineNotReady(RuntimeError):
    """Пакет движка не установлен или не загрузился."""

    def __init__(self, engine_id: str, error: str = "") -> None:
        item = CATALOG.get(engine_id)
        title = item.title if item else engine_id
        hint = install_hint(engine_id) if item else ""
        message = f"Движок «{title}» не готов. {hint}".strip()
        if error:
            message += f" Ошибка: {error}"
        super().__init__(message)
        self.engine_id = engine_id


def spec(engine_id: str) -> EngineSpec:
    try:
        return CATALOG[engine_id]
    except KeyError as exc:
        raise ValueError(f"Неизвестный движок «{engine_id}». Доступны: {', '.join(CATALOG)}") from exc


def known_engine(engine_id: str) -> bool:
    return engine_id in CATALOG


def prefix_of(engine_id: str) -> str:
    return CATALOG[engine_id].prefix


def engine_of_voice(voice_id: str) -> str:
    """Движок по id голоса. Без префикса — piper-ru."""
    if ":" not in voice_id:
        return DEFAULT_ENGINE
    prefix = voice_id.split(":", 1)[0]
    for item in CATALOG.values():
        if item.prefix and item.prefix == prefix:
            return item.id
    return DEFAULT_ENGINE


def voice_id(engine_id: str, native: str) -> str:
    prefix = CATALOG[engine_id].prefix
    return f"{prefix}:{native}" if prefix else native


def native_voice(voice_id: str) -> str:
    return voice_id.split(":", 1)[1] if ":" in voice_id else voice_id


def license_of(engine_id: str, voice: str) -> tuple[str, bool]:
    if engine_id == DEFAULT_ENGINE:
        from . import models

        item = models.CATALOG.get(voice)
        if item is not None:
            return item.license, item.commercial
    item = CATALOG[engine_id]
    return item.weights_license, item.commercial


# --- согласие на некоммерческие веса --------------------------------------


_consent_lock = threading.Lock()


def _read_json(path, default):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default
    return data if isinstance(data, dict) else default


def _write_json(path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def consent(engine_id: str) -> dict | None:
    return _read_json(settings.consent_path, {}).get(engine_id)


def consent_given(engine_id: str) -> bool:
    item = consent(engine_id)
    return bool(item and item.get("accepted"))


def grant_consent(engine_id: str, by: str, accepted: bool) -> dict:
    item = spec(engine_id)
    if item.commercial:
        return {"accepted": True, "by": by, "at": ""}
    if not accepted or not by.strip():
        raise ValueError(
            "Для некоммерческих весов нужно подтверждение и имя того, кто принимает условия."
        )
    record = {"accepted": True, "by": by.strip()[:120], "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    with _consent_lock:
        data = _read_json(settings.consent_path, {})
        data[engine_id] = record
        _write_json(settings.consent_path, data)
    return record


def require_consent(engine_id: str) -> None:
    item = spec(engine_id)
    if item.commercial or consent_given(engine_id):
        return
    raise LicenseConsentError(
        f"Веса «{item.title}» распространяются по {item.weights_license} и разрешены "
        "только для личного использования. Подтвердите согласие в настройках движка."
    )


# --- установка -------------------------------------------------------------


_install_lock = threading.Lock()


def _read_state() -> dict:
    return _read_json(settings.engine_state_path, {})


def _write_state(data: dict) -> None:
    _write_json(settings.engine_state_path, data)


def install_state(engine_id: str) -> dict:
    return dict(_read_state().get(engine_id, {}))


def packages_of(engine_id: str) -> tuple[str, ...]:
    item = spec(engine_id)
    return item.pip_packages or ((item.package,) if item.package else ())


def uses_runtime(engine_id: str) -> bool:
    """Ставить движок в отдельное окружение и запускать воркером.

    В сборке PyInstaller своего pip нет — только так (ADR-0018). Из исходников
    движок ставится в текущее окружение, но MAV_ENGINE_RUNTIME=worker включает
    отдельное окружение и там.
    """
    item = spec(engine_id)
    if item.kind != "optional" or not packages_of(engine_id):
        return False
    mode = os.environ.get("MAV_ENGINE_RUNTIME", "").strip().lower()
    if mode == "worker":
        return True
    if mode == "direct":
        return False
    return bool(getattr(sys, "frozen", False))


def installable(engine_id: str) -> bool:
    item = spec(engine_id)
    if item.kind != "optional" or not packages_of(engine_id):
        return False
    if uses_runtime(engine_id):
        from . import runtime

        return runtime.provision_supported()
    return True


def install_hint(engine_id: str) -> str:
    item = spec(engine_id)
    if item.kind == "bundled":
        return "Входит в сборку."
    if item.kind == "external":
        return "Укажите MAV_EXTERNAL_URL и голос внешнего сервиса."
    packages = packages_of(engine_id)
    if uses_runtime(engine_id):
        from . import runtime

        if not runtime.provision_supported():
            return (
                "Для этой системы нет проверенного Python. Подключите внешний "
                "сервис (MAV_EXTERNAL_URL) или запустите MAV из исходников."
            )
        return (
            "Устанавливается по кнопке в отдельное окружение в папке данных. "
            f"Python {runtime.PYTHON_VERSION} (~50 МБ) скачается один раз, затем "
            f"pip install {' '.join(packages)}. Веса при первом синтезе."
        )
    if not packages:
        return f"Установите вручную: {item.notes}"
    return f"Установите пакет: pip install {' '.join(packages)}"


def start_install(engine_id: str) -> dict:
    item = spec(engine_id)
    if item.commercial is False:
        require_consent(engine_id)
    if not installable(engine_id):
        raise ValueError(install_hint(engine_id))
    with _install_lock:
        state = _read_state()
        current = state.get(engine_id, {})
        if current.get("state") == "installing":
            return current
        state[engine_id] = {"state": "installing", "log": "", "started": time.time(), "finished": 0}
        _write_state(state)
    threading.Thread(target=_install, args=(engine_id,), daemon=True).start()
    return install_state(engine_id)


def _install(engine_id: str) -> None:
    item = spec(engine_id)
    started = time.time()
    if uses_runtime(engine_id):
        from . import runtime

        last_write = [0.0]

        def on_log(text: str) -> None:
            now = time.time()
            if now - last_write[0] < 1.0:
                return
            last_write[0] = now
            with _install_lock:
                state = _read_state()
                state[engine_id] = {
                    "state": "installing",
                    "log": text[-4000:],
                    "started": started,
                    "finished": 0,
                }
                _write_state(state)

        outcome = runtime.install(
            engine_id, packages_of(engine_id), item.pip_args, item.import_name, on_log
        )
        result = {
            "state": "done" if outcome["ok"] else "error",
            "log": outcome["log"][-4000:] or "Установка не удалась.",
            "started": outcome["started"],
            "finished": outcome["finished"],
        }
    else:
        packages = list(packages_of(engine_id))
        command = [sys.executable, "-m", "pip", "install", *item.pip_args, *packages]
        log.info("Установка движка %s: %s", engine_id, " ".join(command))
        try:
            done = subprocess.run(
                command, capture_output=True, text=True, timeout=1800, check=False
            )
            tail = (done.stdout + "\n" + done.stderr).strip()[-4000:]
            result = {
                "state": "done" if done.returncode == 0 else "error",
                "log": tail,
                "started": time.time(),
                "finished": time.time(),
            }
            if done.returncode != 0:
                result["log"] = f"pip завершился с кодом {done.returncode}.\n{tail}"
        except Exception as exc:  # noqa: BLE001 — сеть, диск, таймаут
            result = {
                "state": "error",
                "log": f"Установка не удалась: {exc}",
                "started": time.time(),
                "finished": time.time(),
            }
    with _install_lock:
        state = _read_state()
        state[engine_id] = result
        _write_state(state)
    from . import runtime
    from .backends import reset

    # Старый воркер держит в памяти прежние пакеты: после установки нужен новый.
    if uses_runtime(engine_id):
        runtime.stop_worker(engine_id)
    reset(engine_id)


# --- внешний сервис --------------------------------------------------------


def external_ready() -> bool:
    return bool(settings.external_url)


def external_voices() -> tuple[str, ...]:
    if not external_ready():
        return ()
    return settings.external_voices or ("default",)


def install_mode(engine_id: str) -> str:
    item = spec(engine_id)
    if item.kind == "bundled":
        return "bundled"
    if item.kind == "external":
        return "external"
    if not packages_of(engine_id):
        return "manual"
    return "runtime" if uses_runtime(engine_id) else "pip"


def public_status() -> list[dict]:
    """Метаданные движков. Готовность добавляет backends.engine_status()."""
    from . import runtime

    result = []
    for item in CATALOG.values():
        state = install_state(item.id)
        result.append(
            {
                "id": item.id,
                "title": item.title,
                "summary": item.summary,
                "kind": item.kind,
                "code_license": item.code_license,
                "weights_license": item.weights_license,
                "commercial": item.commercial,
                "device": item.device,
                "package": item.package,
                "pip_packages": list(item.pip_packages or ((item.package,) if item.package else ())),
                "extra": item.extra,
                "size_mb": item.size_mb,
                "prefix": item.prefix,
                "voices": [
                    {"id": voice_id(item.id, v.id), "name": v.name, "gender": v.gender,
                     "description": v.description}
                    for v in item.voices
                ],
                "languages": list(item.languages),
                "cloning": item.cloning,
                "reference": item.reference,
                "installable": installable(item.id),
                "install_mode": install_mode(item.id),
                "install_state": state.get("state", ""),
                "install_log": state.get("log", "")[-1500:],
                "consent_required": not item.commercial and item.kind != "bundled",
                "consent_given": consent_given(item.id),
                "hint": install_hint(item.id),
                "notes": item.notes,
                "urls": list(item.urls),
                "runtime": runtime.status() if uses_runtime(item.id) else None,
            }
        )
    return result
