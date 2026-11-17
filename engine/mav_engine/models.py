"""Каталог и загрузка моделей голосов.

Голоса Piper для русского языка, запуск через piper-tts (ADR-0012).
Архивы лежат в релизах GitHub проекта sherpa-onnx. Модель ищется сначала в
папке, вложенной в сборку, потом в папке моделей пользователя.
"""

from __future__ import annotations

import os
import shutil
import tarfile
import threading
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from .config import settings

BASE_URL = "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models"
CONNECT_TIMEOUT_SEC = 30
CHUNK = 256 * 1024


@dataclass(frozen=True)
class ModelSpec:
    voice: str
    name: str
    gender: str
    description: str
    folder: str
    onnx: str
    size_mb: int
    # Лицензия набора данных из MODEL_CARD архива. Проверено 15.11.2026.
    license: str
    # Можно ли использовать голос в коммерческих целях. False — нельзя или
    # неизвестно: интерфейс предупреждает об этом.
    commercial: bool

    @property
    def url(self) -> str:
        return f"{BASE_URL}/{self.folder}.tar.bz2"


# Все четыре русских голоса Piper из релиза sherpa-onnx. В сборку входит
# только «Денис». Остальные скачиваются по выбору пользователя, лицензия
# показана в интерфейсе (ADR-0011).
CATALOG: dict[str, ModelSpec] = {
    spec.voice: spec
    for spec in (
        ModelSpec(
            "denis", "Денис", "male", "Мужской, спокойный",
            "vits-piper-ru_RU-denis-medium", "ru_RU-denis-medium.onnx", 64,
            "CC0", True,
        ),
        ModelSpec(
            "dmitri", "Дмитрий", "male", "Мужской, выше и ярче",
            "vits-piper-ru_RU-dmitri-medium", "ru_RU-dmitri-medium.onnx", 64,
            "CC0", True,
        ),
        ModelSpec(
            "irina", "Ирина", "female", "Женский",
            "vits-piper-ru_RU-irina-medium", "ru_RU-irina-medium.onnx", 64,
            "не указана", False,
        ),
        ModelSpec(
            "ruslan", "Руслан", "male", "Мужской, низкий",
            "vits-piper-ru_RU-ruslan-medium", "ru_RU-ruslan-medium.onnx", 64,
            "CC BY-NC-SA 4.0", False,
        ),
    )
}

DEFAULT_VOICE = "denis"


class ModelMissing(RuntimeError):
    """Модель голоса не скачана."""

    def __init__(self, voice: str) -> None:
        spec = CATALOG[voice]
        super().__init__(
            f"Голос «{spec.name}» ещё не скачан ({spec.size_mb} МБ). "
            "Скачайте его и повторите."
        )
        self.voice = voice


def _search_dirs() -> list[Path]:
    dirs = []
    bundled = os.environ.get("MAV_BUNDLED_MODEL_DIR")
    if bundled:
        dirs.append(Path(bundled))
    dirs.append(Path(__file__).resolve().parent / "models")
    dirs.append(settings.model_dir)
    return dirs


def model_dir(voice: str) -> Path | None:
    """Папка установленной модели или None."""
    spec = CATALOG[voice]
    for base in _search_dirs():
        folder = base / spec.folder
        if (folder / spec.onnx).is_file() and (folder / f"{spec.onnx}.json").is_file():
            return folder
    return None


# --- Загрузка --------------------------------------------------------------

_lock = threading.Lock()
# voice -> {"state": downloading|error, "done": байт, "total": байт, "error": текст}
_jobs: dict[str, dict] = {}


def status() -> list[dict]:
    result = []
    for spec in CATALOG.values():
        with _lock:
            job = dict(_jobs.get(spec.voice, {}))
        installed = model_dir(spec.voice) is not None
        state = "installed" if installed else job.get("state", "missing")
        result.append(
            {
                "voice": spec.voice,
                "name": spec.name,
                "size_mb": spec.size_mb,
                "license": spec.license,
                "commercial": spec.commercial,
                "state": state,
                "done": job.get("done", 0),
                "total": job.get("total", 0),
                "error": job.get("error", ""),
            }
        )
    return result


def start_download(voice: str) -> None:
    """Начать загрузку в фоне. Повторный вызов во время загрузки ничего не делает."""
    if voice not in CATALOG:
        raise KeyError(voice)
    if model_dir(voice) is not None:
        return
    with _lock:
        if _jobs.get(voice, {}).get("state") == "downloading":
            return
        _jobs[voice] = {"state": "downloading", "done": 0, "total": 0, "error": ""}
    threading.Thread(target=_download, args=(voice,), daemon=True).start()


def _download(voice: str) -> None:
    spec = CATALOG[voice]
    target = settings.model_dir
    archive = target / f"{spec.folder}.tar.bz2.part"
    staging = target / f"{spec.folder}.unpack"
    try:
        target.mkdir(parents=True, exist_ok=True)
        request = urllib.request.Request(spec.url, headers={"User-Agent": "mav"})
        with urllib.request.urlopen(request, timeout=CONNECT_TIMEOUT_SEC) as response:
            total = int(response.headers.get("Content-Length") or 0)
            with _lock:
                _jobs[voice]["total"] = total
            with archive.open("wb") as handle:
                while True:
                    # Таймаут сокета действует на каждое чтение: обрыв не вешает поток.
                    chunk = response.read(CHUNK)
                    if not chunk:
                        break
                    handle.write(chunk)
                    with _lock:
                        _jobs[voice]["done"] += len(chunk)
        if total and archive.stat().st_size != total:
            raise OSError("загрузка оборвалась")

        shutil.rmtree(staging, ignore_errors=True)
        with tarfile.open(archive, "r:bz2") as tar:
            # filter="data" запрещает выход за папку и особые файлы.
            tar.extractall(staging, filter="data")
        unpacked = staging / spec.folder
        if not (unpacked / spec.onnx).is_file():
            raise OSError("в архиве нет файла модели")
        final = target / spec.folder
        shutil.rmtree(final, ignore_errors=True)
        unpacked.replace(final)
        with _lock:
            _jobs.pop(voice, None)
    except Exception as exc:  # noqa: BLE001 — сеть и диск пользователя
        with _lock:
            _jobs[voice] = {
                "state": "error", "done": 0, "total": 0,
                "error": f"Не удалось скачать голос: {exc}. Проверьте интернет и повторите.",
            }
    finally:
        archive.unlink(missing_ok=True)
        shutil.rmtree(staging, ignore_errors=True)
