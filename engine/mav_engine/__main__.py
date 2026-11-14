"""Точка входа движка: uvicorn на свободном порту.

Порт выбирается так: если задан MAV_PORT — берём его, иначе свободный.
Выбранный порт печатается в stdout строкой PORT=<номер>, чтобы Electron
мог его прочитать.
"""

from __future__ import annotations

import os
import socket
import sys

import uvicorn


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def main() -> int:
    port = int(os.environ.get("MAV_PORT") or _free_port())
    host = "127.0.0.1"

    # Electron читает эту строку, чтобы узнать порт.
    print(f"PORT={port}", flush=True)

    uvicorn.run(
        "mav_engine.app:app",
        host=host,
        port=port,
        log_level=os.environ.get("MAV_LOG_LEVEL", "warning"),
        access_log=False,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
