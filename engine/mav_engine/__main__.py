"""Точка входа движка: uvicorn на свободном порту.

Порт: MAV_PORT, иначе свободный. Адрес: MAV_HOST, по умолчанию 127.0.0.1.
Выбранный порт печатается в stdout строкой PORT=<номер>, чтобы Electron и
лаунчер могли его прочитать.

Если адрес не loopback, а MAV_TOKEN не задан, движок создаёт токен сам и
печатает его строкой TOKEN=<значение>. Токен хранится в папке данных и
не меняется между запусками. Открытый в сеть движок без ключа не запускается
(ADR-0006).
"""

from __future__ import annotations

import os
import secrets
import socket
import sys
from pathlib import Path

LOOPBACK = {"127.0.0.1", "localhost", "::1"}


def _free_port(host: str) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host if host in LOOPBACK else "", 0))
        return int(sock.getsockname()[1])


def _stored_token() -> str:
    """Токен из папки данных. Создаётся при первом запуске в сеть."""
    base = os.environ.get("MAV_DATA_DIR")
    folder = Path(base) if base else Path.home() / ".mav"
    path = folder / "token"
    try:
        token = path.read_text(encoding="utf-8").strip()
        if token:
            return token
    except OSError:
        pass
    token = secrets.token_urlsafe(12)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        path.write_text(token, encoding="utf-8")
        path.chmod(0o600)
    except OSError:
        pass  # папка только для чтения: токен живёт до перезапуска
    return token


def _tls_files():
    """MAV_TLS=1 — HTTPS. Свой сертификат или самоподписанный (ADR-0014)."""
    if os.environ.get("MAV_TLS") != "1":
        return None
    cert, key = os.environ.get("MAV_TLS_CERT"), os.environ.get("MAV_TLS_KEY")
    if cert and key:
        return Path(cert), Path(key)
    from mav_engine.tls import ensure_cert

    base = os.environ.get("MAV_DATA_DIR")
    folder = (Path(base) if base else Path.home() / ".mav") / "tls"
    hosts = [h.strip() for h in os.environ.get("MAV_TLS_HOSTS", "").split(",") if h.strip()]
    return ensure_cert(folder, hosts)


def main() -> int:
    host = os.environ.get("MAV_HOST") or "127.0.0.1"
    port = int(os.environ.get("MAV_PORT") or _free_port(host))

    if host not in LOOPBACK and not os.environ.get("MAV_TOKEN"):
        # До импорта приложения: настройки читают окружение один раз.
        os.environ["MAV_TOKEN"] = _stored_token()
    token = os.environ.get("MAV_TOKEN", "")

    ssl = _tls_files()
    scheme = "https" if ssl else "http"

    print(f"PORT={port}", flush=True)
    print(f"SCHEME={scheme}", flush=True)
    if token:
        print(f"TOKEN={token}", flush=True)
        print(f"Откройте: {scheme}://<адрес этого компьютера>:{port}/?key={token}", flush=True)

    import uvicorn

    # Объект, а не строка импорта: так движок работает и из сборки PyInstaller.
    from mav_engine.app import app

    uvicorn.run(
        app,
        host=host,
        port=port,
        ssl_certfile=str(ssl[0]) if ssl else None,
        ssl_keyfile=str(ssl[1]) if ssl else None,
        log_level=os.environ.get("MAV_LOG_LEVEL", "warning"),
        access_log=False,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
