"""Окружение тяжёлых движков и воркер (ADR-0018)."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tarfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np
import pytest

from mav_engine import engines, runtime
from mav_engine.config import settings


def test_assets_are_pinned():
    assert runtime.ASSETS
    for name, digest in runtime.ASSETS.values():
        assert name.endswith("-install_only.tar.gz")
        assert runtime.RELEASE in name
        assert runtime.PYTHON_VERSION in name
        assert len(digest) == 64
        assert digest == digest.lower()


def test_unknown_platform_has_no_python():
    assert runtime.asset_for("Plan9", "mips") is None
    assert runtime.asset_for("Windows", "AMD64") is not None


def test_safe_extract_rejects_traversal(tmp_path):
    archive = tmp_path / "bad.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        info = tarfile.TarInfo("../evil.txt")
        data = b"x"
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    with pytest.raises(runtime.ProvisionError):
        runtime._safe_extract(archive, tmp_path / "out")


def test_uses_runtime_switches_by_env(monkeypatch):
    monkeypatch.setenv("MAV_ENGINE_RUNTIME", "worker")
    assert engines.uses_runtime("qwen3-tts") is True
    assert engines.uses_runtime("piper-ru") is False
    monkeypatch.setenv("MAV_ENGINE_RUNTIME", "direct")
    assert engines.uses_runtime("qwen3-tts") is False


def test_installable_in_runtime_mode(monkeypatch):
    monkeypatch.setenv("MAV_ENGINE_RUNTIME", "worker")
    assert engines.installable("qwen3-tts") is True
    assert engines.installable("cosyvoice3") is False
    assert engines.install_mode("qwen3-tts") == "runtime"


def test_unready_worker_backend_is_clear(monkeypatch):
    monkeypatch.setenv("MAV_ENGINE_RUNTIME", "worker")
    engines._write_json(settings.engine_state_path, {})
    from mav_engine.backends.worker import WorkerBackend

    with pytest.raises(engines.EngineNotReady) as error:
        WorkerBackend("qwen3-tts").speak("Тест", "qwen3:Vivian")
    assert "Qwen3-TTS" in str(error.value)
    assert "Установить" in str(error.value) or "кнопке" in str(error.value)


class _Alive:
    def poll(self):
        return None

    def terminate(self):
        pass

    def kill(self):
        pass

    def wait(self, timeout=None):
        return 0


def _fake_worker(server_port: int, token: str = "secret"):
    return runtime.Worker(
        engine_id="qwen3-tts", process=_Alive(), port=server_port, token=token
    )


class _SpeakHandler(BaseHTTPRequestHandler):
    token = "secret"
    seen: dict = {}

    def log_message(self, *_args):
        pass

    def do_POST(self):  # noqa: N802 — API stdlib
        length = int(self.headers.get("Content-Length") or 0)
        payload = json.loads(self.rfile.read(length).decode("utf-8"))
        type(self).seen = {
            "auth": self.headers.get("Authorization"),
            "payload": payload,
        }
        if self.headers.get("Authorization") != f"Bearer {self.token}":
            self.send_response(401)
            self.end_headers()
            return
        data = np.array([0.1, -0.2, 0.3], dtype="<f4").tobytes()
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("X-Sample-Rate", "48000")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def test_worker_backend_reads_audio(monkeypatch):
    server = ThreadingHTTPServer(("127.0.0.1", 0), _SpeakHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    worker = _fake_worker(server.server_address[1])
    monkeypatch.setitem(runtime._workers, "qwen3-tts", worker)
    try:
        from mav_engine.backends.worker import WorkerBackend

        backend = WorkerBackend("qwen3-tts")
        sound, rate = backend.speak("Привет", "qwen3:Vivian")
        assert rate == 48000
        assert np.allclose(sound, [0.1, -0.2, 0.3])
        assert _SpeakHandler.seen["auth"] == "Bearer secret"
        assert _SpeakHandler.seen["payload"]["voice"] == "Vivian"
        assert _SpeakHandler.seen["payload"]["text"] == "Привет"
    finally:
        runtime._workers.pop("qwen3-tts", None)
        server.shutdown()
        server.server_close()


class _EmptyThenAudioHandler(BaseHTTPRequestHandler):
    token = "secret"
    calls = 0

    def log_message(self, *_args):
        pass

    def do_POST(self):  # noqa: N802 — API stdlib
        length = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(length)
        type(self).calls += 1
        if type(self).calls == 1:
            data = b""
        else:
            data = np.array([0.5, -0.5], dtype="<f4").tobytes()
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("X-Sample-Rate", "24000")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def test_speak_retries_empty_audio(monkeypatch):
    server = ThreadingHTTPServer(("127.0.0.1", 0), _EmptyThenAudioHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    worker = _fake_worker(server.server_address[1])
    monkeypatch.setitem(runtime._workers, "qwen3-tts", worker)
    try:
        _EmptyThenAudioHandler.calls = 0
        from mav_engine.backends.worker import WorkerBackend

        sound, rate = WorkerBackend("qwen3-tts").speak("Привет", "qwen3:Vivian")
        assert _EmptyThenAudioHandler.calls == 2
        assert rate == 24000
        assert np.allclose(sound, [0.5, -0.5])
    finally:
        runtime._workers.pop("qwen3-tts", None)
        server.shutdown()
        server.server_close()


def test_install_uses_runtime_python(monkeypatch):
    monkeypatch.setattr(runtime, "ensure_python", lambda on_log=None, timeout=1800: Path("py"))
    calls = []

    def fake_run(command, on_log, timeout=7200):
        calls.append(command)
        return 0, "ok"

    monkeypatch.setattr(runtime, "_run", fake_run)
    outcome = runtime.install("qwen3-tts", ("qwen-tts>=0.1.1",), import_name="")
    assert outcome["ok"] is True
    command = calls[0]
    assert command[:4] == ["py", "-m", "pip", "install"]
    assert "qwen-tts>=0.1.1" in command
    assert "numpy>=1.24" in command


def test_install_reports_probe_failure(monkeypatch):
    monkeypatch.setattr(runtime, "ensure_python", lambda on_log=None, timeout=1800: Path("py"))
    monkeypatch.setattr(runtime, "_run", lambda command, on_log, timeout=7200: (0, "ok"))

    class Failed:
        returncode = 1
        stdout = ""
        stderr = "No module named 'qwen_tts'"

    monkeypatch.setattr(runtime.subprocess, "run", lambda *args, **kwargs: Failed())
    outcome = runtime.install("qwen3-tts", ("qwen-tts",), import_name="qwen_tts")
    assert outcome["ok"] is False
    assert "qwen_tts" in outcome["log"]


def test_worker_speaks_with_stub(tmp_path):
    import urllib.request

    engine_dir = Path(__file__).resolve().parents[1]
    env = dict(os.environ)
    env.update(
        {
            "PYTHONPATH": str(engine_dir),
            "MAV_ENGINE_RUNTIME": "direct",
            "MAV_WORKER_TOKEN": "smoke",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUNBUFFERED": "1",
            "MAV_DATA_DIR": str(tmp_path),
        }
    )
    process = subprocess.Popen(
        [sys.executable, str(engine_dir / "mav_worker.py"), "--engine", "stub"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        env=env,
    )
    try:
        line = process.stdout.readline()
        assert line.startswith("PORT="), process.stderr.read()
        port = int(line.strip().split("=", 1)[1])
        payload = json.dumps({"text": "Проверка", "voice": "sveta"}).encode("utf-8")
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}/speak",
            data=payload,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer smoke",
            },
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            body = response.read()
            assert response.headers["X-Sample-Rate"] == "24000"
        assert len(body) > 1000
        assert len(body) % 4 == 0
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
