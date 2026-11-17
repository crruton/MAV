"""Самоподписанный сертификат для HTTPS в домашней сети."""

from __future__ import annotations

from cryptography import x509

from mav_engine.tls import VALID_DAYS, ensure_cert


def _names(cert_path):
    cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
    alt = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    return cert, {str(v) for v in alt.get_values_for_type(x509.IPAddress)} | set(
        alt.get_values_for_type(x509.DNSName)
    )


def test_cert_covers_lan_address_and_localhost(tmp_path):
    cert_path, key_path = ensure_cert(tmp_path, ["192.168.1.50"])
    cert, names = _names(cert_path)
    assert {"192.168.1.50", "127.0.0.1", "localhost"} <= names
    assert (cert.not_valid_after_utc - cert.not_valid_before_utc).days <= VALID_DAYS
    assert key_path.read_bytes().startswith(b"-----BEGIN PRIVATE KEY-----")


def test_cert_reused_until_hosts_change(tmp_path):
    first, _ = ensure_cert(tmp_path, ["192.168.1.50"])
    stamp = first.read_bytes()
    assert ensure_cert(tmp_path, ["192.168.1.50"])[0].read_bytes() == stamp
    changed, _ = ensure_cert(tmp_path, ["10.0.0.7"])
    assert changed.read_bytes() != stamp
    assert "10.0.0.7" in _names(changed)[1]
