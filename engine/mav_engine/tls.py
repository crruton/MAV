"""HTTPS для доступа из домашней сети (ADR-0014).

Браузер даёт микрофон только по HTTPS или на localhost. Телефону в той же
сети нужен HTTPS, поэтому движок умеет сам выпустить самоподписанный
сертификат на адреса компьютера. Браузер покажет предупреждение: сертификат
никем не подписан. Свой сертификат задаётся MAV_TLS_CERT и MAV_TLS_KEY.
"""

from __future__ import annotations

import ipaddress
import json
import socket
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Apple не принимает сертификаты дольше 825 дней.
VALID_DAYS = 825


def ensure_cert(folder: Path, hosts: list[str]) -> tuple[Path, Path]:
    """Сертификат на hosts. Выпускается заново, если набор адресов изменился."""
    folder.mkdir(parents=True, exist_ok=True)
    cert_path, key_path, meta_path = folder / "cert.pem", folder / "key.pem", folder / "hosts.json"
    names = sorted({"localhost", "127.0.0.1", socket.gethostname(), *[h for h in hosts if h]})
    try:
        same = json.loads(meta_path.read_text(encoding="utf-8")) == names
    except (OSError, json.JSONDecodeError):
        same = False
    if same and cert_path.is_file() and key_path.is_file():
        return cert_path, key_path

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "MAV локальный сервис")])
    alt = []
    for name in names:
        try:
            alt.append(x509.IPAddress(ipaddress.ip_address(name)))
        except ValueError:
            alt.append(x509.DNSName(name))
    now = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=VALID_DAYS))
        .add_extension(x509.SubjectAlternativeName(alt), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False
        )
        .sign(key, hashes.SHA256())
    )
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    try:
        key_path.chmod(0o600)
    except OSError:
        pass
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    meta_path.write_text(json.dumps(names), encoding="utf-8")
    return cert_path, key_path
