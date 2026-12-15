"""Отдельное окружение для тяжёлых движков синтеза.

Собранное приложение несёт только piper: torch и модели на гигабайты в
установщик не входят (ADR-0016). Тяжёлый движок ставится по кнопке в папку
данных: рядом скачивается переносимый Python, пакеты ставятся в него через
pip, а синтез идёт в отдельном процессе-воркере (ADR-0018).

Почему так:

- PyInstaller-сборка не умеет ставить пакеты: внутри нет pip и stdlib.
- Отдельный Python не трогает системный и не требует прав администратора.
- Воркер падает отдельно от сервиса: ошибка модели не роняет интерфейс.

Версия Python и SHA256 закреплены: скачивается только проверенный архив с
github.com/astral-sh/python-build-standalone.
"""

from __future__ import annotations

import atexit
import hashlib
import json
import logging
import os
import platform
import re
import secrets
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .config import settings

log = logging.getLogger("mav_engine.runtime")

RELEASE = "20261211"
PYTHON_VERSION = "3.12.16"
BASE_URL = (
    "https://github.com/astral-sh/python-build-standalone/releases/download/"
    f"{RELEASE}"
)

# (system, machine) -> (имя файла, SHA256). Хеши из SHA256SUMS того же релиза.
ASSETS: dict[tuple[str, str], tuple[str, str]] = {
    ("Windows", "AMD64"): (
        f"cpython-{PYTHON_VERSION}+{RELEASE}-x86_64-pc-windows-msvc-install_only.tar.gz",
        "f9dad5bbd14035202bf9598e2032ac15d3036b6ab3e1acaaa13d3f9986168b82",
    ),
    ("Windows", "ARM64"): (
        f"cpython-{PYTHON_VERSION}+{RELEASE}-aarch64-pc-windows-msvc-install_only.tar.gz",
        "4b3ad08eb81c6a92a6f2311f2acaf9c38f00e2c73c87c7985c4a42d6062bfc2c",
    ),
    ("Linux", "x86_64"): (
        f"cpython-{PYTHON_VERSION}+{RELEASE}-x86_64-unknown-linux-gnu-install_only.tar.gz",
        "cd959f38722c05b785b263c2514ef9fae32ee0f216de415986e673d6af73dda7",
    ),
    ("Linux", "aarch64"): (
        f"cpython-{PYTHON_VERSION}+{RELEASE}-aarch64-unknown-linux-gnu-install_only.tar.gz",
        "8a128b065cf47c8bc1a1d2174b590e5a0243f0d9fb70387b006d78129f4934a1",
    ),
    ("Darwin", "arm64"): (
        f"cpython-{PYTHON_VERSION}+{RELEASE}-aarch64-apple-darwin-install_only.tar.gz",
        "d23c2f686408b109ed02e3ad3aa23cbd7dcc2da2cc98b52a7992f1b368a74d97",
    ),
    ("Darwin", "x86_64"): (
        f"cpython-{PYTHON_VERSION}+{RELEASE}-x86_64-apple-darwin-install_only.tar.gz",
        "d642d077d284f2cb95c9ddef23f186257f3383ea6a8d249c54cb4129f6f0a88e",
    ),
}

# Без numpy не работает ни один бэкенд, soundfile нужен части движков.
BASE_PACKAGES = ("numpy>=1.24", "soundfile>=0.12")


class ProvisionError(RuntimeError):
    """Окружение не удалось подготовить: сеть, диск, архив."""


@dataclass
class Worker:
    engine_id: str
    process: subprocess.Popen
    port: int
    token: str
    tail: list[str] = field(default_factory=list)
    reader: threading.Thread | None = None

    def alive(self) -> bool:
        return self.process.poll() is None

    def error_text(self) -> str:
        return "".join(self.tail)[-1200:].strip()


_lock = threading.RLock()
_workers: dict[str, Worker] = {}
_provision_lock = threading.Lock()


# --- пути -------------------------------------------------------------------


def runtime_dir() -> Path:
    return settings.engines_dir / "runtime"


def python_exe() -> Path:
    """Python отдельного окружения. MAV_RUNTIME_PYTHON — для проверки и тестов."""
    override = os.environ.get("MAV_RUNTIME_PYTHON", "").strip()
    if override:
        return Path(override)
    name = "python.exe" if os.name == "nt" else "bin/python3"
    return runtime_dir() / name


def python_available() -> bool:
    return python_exe().is_file()


def asset_for(system: str | None = None, machine: str | None = None):
    system = system or platform.system()
    machine = machine or platform.machine()
    return ASSETS.get((system, machine))


def provision_supported() -> bool:
    return asset_for() is not None


def source_root() -> Path:
    """Где лежат исходники mav_engine и mav_worker.py.

    В сборке electron-builder кладёт их в resources/py: PyInstaller-архив
    исходников наружу не отдаёт, а воркеру нужен обычный Python.
    """
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parents[1] / "py"
    return Path(__file__).resolve().parents[1]


def worker_script() -> Path:
    return source_root() / "mav_worker.py"


# --- подготовка Python ------------------------------------------------------


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _download(url: str, target: Path, on_log) -> None:
    on_log(f"Скачиваю Python {PYTHON_VERSION}: {url}")
    request = urllib.request.Request(url, headers={"User-Agent": "MAV-runtime"})
    with urllib.request.urlopen(request, timeout=120) as response:
        total = int(response.headers.get("Content-Length") or 0)
        done = 0
        with target.open("wb") as handle:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                handle.write(chunk)
                done += len(chunk)
                if total and done // (8 * 1024 * 1024) != (done - len(chunk)) // (8 * 1024 * 1024):
                    on_log(f"Python: {done * 100 // total}% из {total // (1024 * 1024)} МБ")
    if target.stat().st_size == 0:
        raise ProvisionError("Скачанный архив Python пуст.")


def _safe_extract(archive: Path, target: Path) -> None:
    """Распаковать архив, не выходя за пределы target."""
    target.mkdir(parents=True, exist_ok=True)
    root = target.resolve()
    with tarfile.open(archive, "r:gz") as tar:
        for member in tar.getmembers():
            if member.name.startswith(("/", "\\")) or ".." in Path(member.name).parts:
                raise ProvisionError(f"Архив Python содержит недопустимый путь: {member.name}")
            if member.issym() or member.islnk():
                base = root if member.islnk() else (root / member.name).parent
                link = base / member.linkname
                if root not in link.resolve().parents and link.resolve() != root:
                    raise ProvisionError("Архив Python содержит ссылку за пределы папки.")
        tar.extractall(root, filter="data")


def ensure_python(on_log=None, timeout: int = 1800) -> Path:
    """Вернуть Python окружения, скачав его при первом обращении."""
    on_log = on_log or (lambda _line: None)
    exe = python_exe()
    if exe.is_file():
        return exe
    if os.environ.get("MAV_RUNTIME_PYTHON", "").strip():
        raise ProvisionError(
            f"MAV_RUNTIME_PYTHON указывает на {exe}, но файла нет."
        )
    asset = asset_for()
    if asset is None:
        raise ProvisionError(
            f"Для {platform.system()} {platform.machine()} нет проверенного Python. "
            "Подключите внешний TTS-сервис (MAV_EXTERNAL_URL)."
        )
    name, expected = asset
    with _provision_lock:
        if exe.is_file():
            return exe
        target = runtime_dir()
        staging = Path(tempfile.mkdtemp(prefix="mav-python-", dir=str(settings.engines_dir)))
        archive = staging / name
        try:
            _download(f"{BASE_URL}/{name}", archive, on_log)
            actual = _sha256(archive)
            if actual != expected:
                raise ProvisionError(
                    "Контрольная сумма Python не совпала: архив повреждён или подменён."
                )
            on_log("Контрольная сумма Python совпала. Распаковываю.")
            unpacked = staging / "unpack"
            _safe_extract(archive, unpacked)
            src = unpacked / "python"
            if not src.is_dir():
                raise ProvisionError("В архиве Python нет папки python.")
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                shutil.rmtree(target, ignore_errors=True)
            shutil.move(str(src), str(target))
            marker = {
                "python": PYTHON_VERSION,
                "release": RELEASE,
                "asset": name,
                "sha256": expected,
                "installed": time.strftime("%Y-%m-%dT%H:%M:%S"),
            }
            (target / "mav-runtime.json").write_text(
                json.dumps(marker, ensure_ascii=False, indent=1), encoding="utf-8"
            )
            on_log(f"Python {PYTHON_VERSION} готов: {exe}")
            return exe
        except (urllib.error.URLError, OSError, tarfile.TarError) as exc:
            raise ProvisionError(f"Не удалось подготовить Python: {exc}") from exc
        finally:
            shutil.rmtree(staging, ignore_errors=True)


def _env() -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONNOUSERSITE"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    env["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
    env["HF_HOME"] = str(settings.hf_dir)
    env["HF_HUB_DISABLE_TELEMETRY"] = "1"
    return env


def _run(command: list[str], on_log, timeout: int = 7200) -> tuple[int, str]:
    """Запустить команду и отдавать её вывод построчно."""
    process = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        env=_env(),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
    )
    tail: list[str] = []
    started = time.monotonic()
    assert process.stdout is not None
    for line in process.stdout:
        text = line.rstrip()
        if not text:
            continue
        tail.append(text)
        del tail[:-120]
        on_log("\n".join(tail)[-4000:])
        if time.monotonic() - started > timeout:
            process.kill()
            tail.append("Установка остановлена по таймауту.")
            break
    code = process.wait()
    return code, "\n".join(tail)[-6000:]


def install(
    engine_id: str,
    packages: tuple[str, ...],
    pip_args: tuple[str, ...] = (),
    import_name: str = "",
    on_log=None,
) -> dict:
    """Поставить пакеты движка в отдельное окружение."""
    on_log = on_log or (lambda _text: None)
    started = time.time()
    try:
        exe = ensure_python(on_log)
        command = [
            str(exe), "-m", "pip", "install",
            "--no-input", "--disable-pip-version-check", "--progress-bar", "off",
            *pip_args, *packages, *BASE_PACKAGES,
        ]
        on_log(f"Установка {engine_id}: {' '.join(packages)}")
        code, tail = _run(command, on_log)
        if code == 0 and import_name:
            on_log(f"Проверяю импорт {import_name}.")
            probe = [str(exe), "-c", f"import {import_name}"]
            try:
                check = subprocess.run(
                    probe, capture_output=True, text=True, encoding="utf-8",
                    errors="replace", timeout=300, env=_env(),
                )
            except subprocess.TimeoutExpired:
                code = 1
                tail += "\nПроверка импорта не уложилась в 5 минут."
            else:
                if check.returncode != 0:
                    code = check.returncode
                    tail += "\n" + (check.stderr or check.stdout)[-2000:]
        return {
            "ok": code == 0,
            "log": tail,
            "started": started,
            "finished": time.time(),
        }
    except ProvisionError as exc:
        return {
            "ok": False,
            "log": str(exc),
            "started": started,
            "finished": time.time(),
        }
    except Exception as exc:  # noqa: BLE001 — сеть, диск, таймаут
        log.exception("Установка движка %s", engine_id)
        return {
            "ok": False,
            "log": f"Установка не удалась: {exc}",
            "started": started,
            "finished": time.time(),
        }


# --- воркер -----------------------------------------------------------------


def _health(worker: Worker, timeout: float = 3.0) -> bool:
    request = urllib.request.Request(
        f"http://127.0.0.1:{worker.port}/health",
        headers={"Authorization": f"Bearer {worker.token}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status == 200
    except (urllib.error.URLError, OSError):
        return False


def _start(engine_id: str, timeout: int | None = None) -> Worker:
    script = worker_script()
    if not script.is_file():
        raise ProvisionError(
            f"Не найден воркер движка: {script}. Пересоберите приложение."
        )
    exe = ensure_python()
    token = secrets.token_urlsafe(24)
    env = _env()
    env.update(
        {
            "MAV_ENGINE_RUNTIME": "direct",
            "MAV_DATA_DIR": str(settings.data_dir),
            "MAV_WORKER_TOKEN": token,
            "PYTHONPATH": os.pathsep.join(
                [str(source_root()), env.get("PYTHONPATH", "")]
            ).strip(os.pathsep),
        }
    )
    log.info("Запуск воркера %s: %s", engine_id, exe)
    process = subprocess.Popen(
        [str(exe), str(script), "--engine", engine_id],
        cwd=str(source_root()),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
    )
    worker = Worker(engine_id=engine_id, process=process, port=0, token=token)
    ready = threading.Event()

    def read() -> None:
        assert process.stdout is not None
        for line in process.stdout:
            text = line.rstrip()
            if not text:
                continue
            worker.tail.append(text)
            del worker.tail[:-80]
            match = re.search(r"PORT=(\d+)", text)
            if match:
                worker.port = int(match.group(1))
                ready.set()
            elif text.startswith("WORKER_ERROR="):
                worker.tail.append(text)

    worker.reader = threading.Thread(target=read, name=f"mav-worker-{engine_id}", daemon=True)
    worker.reader.start()
    limit = timeout if timeout is not None else settings.worker_start_timeout
    if not ready.wait(limit):
        _kill(worker)
        raise ProvisionError(
            f"Воркер «{engine_id}» не запустился за {limit} с. {worker.error_text()}"
        )
    deadline = time.monotonic() + min(10, limit)
    while time.monotonic() < deadline:
        if not worker.alive():
            raise ProvisionError(
                f"Воркер «{engine_id}» завершился при запуске. {worker.error_text()}"
            )
        if _health(worker):
            log.info("Воркер %s готов на порту %s", engine_id, worker.port)
            return worker
        time.sleep(0.2)
    _kill(worker)
    raise ProvisionError(
        f"Воркер «{engine_id}» не ответил на /health. {worker.error_text()}"
    )


def _kill(worker: Worker) -> None:
    try:
        if worker.alive():
            worker.process.terminate()
            try:
                worker.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                worker.process.kill()
    except OSError:
        pass


def worker_running(engine_id: str) -> bool:
    with _lock:
        worker = _workers.get(engine_id)
        return bool(worker and worker.alive())


def _worker(engine_id: str) -> Worker:
    with _lock:
        worker = _workers.get(engine_id)
        if worker and worker.alive():
            return worker
        if worker:
            _kill(worker)
            _workers.pop(engine_id, None)
        worker = _start(engine_id)
        _workers[engine_id] = worker
        return worker


def stop_worker(engine_id: str) -> None:
    with _lock:
        worker = _workers.pop(engine_id, None)
    if not worker:
        return
    if worker.alive():
        request = urllib.request.Request(
            f"http://127.0.0.1:{worker.port}/shutdown",
            method="POST",
            headers={"Authorization": f"Bearer {worker.token}"},
        )
        try:
            urllib.request.urlopen(request, timeout=3).read()
        except (urllib.error.URLError, OSError):
            pass
        try:
            worker.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            _kill(worker)


def stop_all() -> None:
    for engine_id in list(_workers):
        stop_worker(engine_id)


atexit.register(stop_all)


def _request(engine_id: str, payload: dict, timeout: int) -> tuple[np.ndarray, int]:
    worker = _worker(engine_id)
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        f"http://127.0.0.1:{worker.port}/speak",
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "Authorization": f"Bearer {worker.token}",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
            rate = int(response.headers.get("X-Sample-Rate") or 24000)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        try:
            message = json.loads(detail).get("message") or detail
        except json.JSONDecodeError:
            message = detail or f"HTTP {exc.code}"
        error = RuntimeError(message[:1000])
        error.code = exc.code  # type: ignore[attr-defined]
        raise error from exc
    if not raw:
        return np.zeros(0, dtype=np.float32), rate
    return np.frombuffer(raw, dtype="<f4").astype(np.float32, copy=True), rate


def speak(
    engine_id: str,
    text: str,
    voice: str,
    speed: float = 1.0,
    expressiveness: float | None = None,
    rhythm: float | None = None,
    reference: str | None = None,
    reference_text: str | None = None,
) -> tuple[np.ndarray, int]:
    """Синтез в воркере. При падении процесса — один перезапуск."""
    payload = {
        "text": text,
        "voice": voice,
        "speed": speed,
        "expressiveness": expressiveness,
        "rhythm": rhythm,
        "reference": reference,
        "reference_text": reference_text,
    }
    timeout = settings.worker_timeout
    try:
        sound, rate = _request(engine_id, payload, timeout)
    except urllib.error.URLError as exc:
        log.warning("Воркер %s недоступен: %s. Перезапускаю.", engine_id, exc)
        with _lock:
            worker = _workers.pop(engine_id, None)
        if worker:
            _kill(worker)
        return _request(engine_id, payload, timeout)
    if sound.size == 0:
        # Первая генерация сразу после скачивания весов иногда отдаёт пустой
        # массив: модель уже загружена, повтор проходит за секунды.
        log.warning("Воркер %s вернул пустой звук. Повторяю запрос.", engine_id)
        return _request(engine_id, payload, timeout)
    return sound, rate


def status() -> dict:
    """Краткое состояние окружения для /v1/engines."""
    return {
        "supported": provision_supported(),
        "python": PYTHON_VERSION,
        "python_ready": python_available(),
        "path": str(runtime_dir()),
        "workers": sorted(
            engine_id for engine_id, worker in _workers.items() if worker.alive()
        ),
    }
