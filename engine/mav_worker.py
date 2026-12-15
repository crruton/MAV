"""Воркер тяжёлого движка: отдельный процесс в окружении из ~/.mav.

Запускается движком MAV, когда пользователь поставил движок по кнопке
(ADR-0018). Воркер не импортирует fastapi и uvicorn: только бэкенд движка и
stdlib. Общается по loopback, порт выбирает сам и печатает строкой PORT=.

Запросы:

- `GET /health` — готовность;
- `POST /speak` — JSON с текстом и голосом, ответ — float32le;
- `POST /shutdown` — корректная остановка.

Все запросы, кроме /health, требуют `Authorization: Bearer <token>`.
Токен приходит в MAV_WORKER_TOKEN и не пишется на диск.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np

MAX_BODY = 2 * 1024 * 1024


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "MAVWorker/1"
    engine: str = ""
    backend = None
    token: str = ""

    def log_message(self, fmt: str, *args) -> None:  # noqa: A003 — API stdlib
        sys.stderr.write("worker: " + (fmt % args) + "\n")

    def _authorized(self) -> bool:
        if not self.token:
            return True
        given = self.headers.get("Authorization", "")
        expected = f"Bearer {self.token}"
        return secrets.compare_digest(given, expected)

    def _json(self, status: int, payload: dict) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > MAX_BODY:
            raise ValueError("Пустой или слишком большой запрос.")
        raw = self.rfile.read(length)
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Ожидался объект JSON.")
        return data

    def do_GET(self) -> None:  # noqa: N802 — API stdlib
        if self.path.split("?", 1)[0] != "/health":
            self._json(404, {"message": "Неизвестный путь."})
            return
        self._json(
            200,
            {
                "ok": True,
                "engine": self.engine,
                "pid": os.getpid(),
                "version": "1",
            },
        )

    def do_POST(self) -> None:  # noqa: N802 — API stdlib
        path = self.path.split("?", 1)[0]
        if not self._authorized():
            self._json(401, {"message": "Нет доступа к воркеру."})
            return
        try:
            if path == "/speak":
                self._speak()
            elif path == "/shutdown":
                self._json(200, {"ok": True})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
            else:
                self._json(404, {"message": "Неизвестный путь."})
        except Exception as exc:  # noqa: BLE001 — ошибка модели не роняет воркер
            status = 503 if exc.__class__.__name__ == "EngineNotReady" else 500
            self._json(status, {"message": str(exc), "type": exc.__class__.__name__})
            sys.stderr.write(traceback.format_exc())

    def _speak(self) -> None:
        payload = self._body()
        text = str(payload.get("text") or "")
        voice = str(payload.get("voice") or "")
        if not text.strip():
            raise ValueError("Пустой текст.")
        sound, rate = self.backend.speak(
            text,
            voice,
            speed=float(payload.get("speed") or 1.0),
            expressiveness=payload.get("expressiveness"),
            rhythm=payload.get("rhythm"),
            reference=payload.get("reference"),
            reference_text=payload.get("reference_text"),
        )
        array = np.asarray(sound, dtype=np.float32)
        if array.ndim > 1:
            array = array.reshape(-1)
        if array.size == 0:
            raise RuntimeError("Движок вернул пустой звук.")
        data = array.astype("<f4", copy=False).tobytes()
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("X-Sample-Rate", str(int(rate)))
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def main() -> int:
    parser = argparse.ArgumentParser(description="Воркер движка MAV")
    parser.add_argument("--engine", required=True)
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()

    os.environ.setdefault("MAV_ENGINE_RUNTIME", "direct")
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

    from mav_engine.backends import get_backend

    backend = get_backend(args.engine)
    token = os.environ.get("MAV_WORKER_TOKEN", "")
    try:
        ready = backend.ready()
    except Exception as exc:  # noqa: BLE001 — кривая установка должна быть видна
        print(f"WORKER_ERROR={exc}", file=sys.stderr, flush=True)
        return 3
    if not ready:
        print(f"WORKER_ERROR={backend.install_hint()}", file=sys.stderr, flush=True)
        return 3

    Handler.engine = args.engine
    Handler.backend = backend
    Handler.token = token
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    server.daemon_threads = True
    port = server.server_address[1]
    print(f"PORT={port}", flush=True)
    print(f"ENGINE={args.engine}", flush=True)
    try:
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
