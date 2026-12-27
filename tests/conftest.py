"""Shared test environment: fresh empty DATA_DIR, local STARTTLS SMTP receiver, in-process FastAPI client."""

from __future__ import annotations

import datetime
import ipaddress
import os
import socket
import ssl
import threading
import time
from email import message_from_bytes
from pathlib import Path
from typing import Callable
from urllib.parse import quote

import pytest
from aiosmtpd.controller import Controller
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from fastapi.testclient import TestClient

from app.main import app


class CapturingSMTP:
    def __init__(self) -> None:
        self.messages: list[dict] = []
        self._condition = threading.Condition()

    async def handle_DATA(self, server, session, envelope):
        parsed = message_from_bytes(envelope.content)
        subject = str(parsed.get("Subject") or "")
        to_header = str(parsed.get("To") or "")
        from_header = str(parsed.get("From") or "")
        if parsed.is_multipart():
            parts = []
            for part in parsed.walk():
                if part.get_content_type() == "text/plain":
                    payload = part.get_payload(decode=True) or b""
                    parts.append(payload.decode(part.get_content_charset() or "utf-8", "replace"))
            text = "\n".join(parts)
        else:
            payload = parsed.get_payload(decode=True) or b""
            text = payload.decode(parsed.get_content_charset() or "utf-8", "replace")
        record = {
            "mail_from": envelope.mail_from,
            "rcpt_tos": list(envelope.rcpt_tos),
            "raw": envelope.content,
            "subject": subject,
            "to": to_header,
            "from": from_header,
            "text": text,
        }
        with self._condition:
            self.messages.append(record)
            self._condition.notify_all()
        return "250 Message accepted for delivery"

    def clear(self) -> None:
        with self._condition:
            self.messages.clear()

    def wait_for(self, predicate: Callable[[dict], bool], timeout: float = 4.0) -> dict | None:
        deadline = time.monotonic() + timeout
        with self._condition:
            while True:
                for message in self.messages:
                    if predicate(message):
                        return message
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                self._condition.wait(remaining)


def _make_certificate(folder: Path) -> tuple[Path, Path]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=30))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(
            x509.SubjectAlternativeName(
                [
                    x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
                    x509.DNSName("localhost"),
                ]
            ),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    certfile = folder / "smtp-cert.pem"
    keyfile = folder / "smtp-key.pem"
    certfile.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    keyfile.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption(),
        )
    )
    return certfile, keyfile


def _free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


@pytest.fixture()
def smtp_server(tmp_path, monkeypatch):
    certfile, keyfile = _make_certificate(tmp_path)
    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.load_cert_chain(str(certfile), str(keyfile))
    capture = CapturingSMTP()

    def auth_callback(mechanism, login, password):
        return login == b"con101" and password == b"secret"

    port = _free_port()
    controller = Controller(
        capture,
        hostname="127.0.0.1",
        port=port,
        tls_context=server_context,
        auth_callback=auth_callback,
        auth_required=False,
    )
    controller.start()
    monkeypatch.setenv("SSL_CERT_FILE", str(certfile))
    monkeypatch.setenv("SMTP_HOST", "127.0.0.1")
    monkeypatch.setenv("SMTP_PORT", str(port))
    monkeypatch.setenv("SMTP_USER", "con101")
    monkeypatch.setenv("SMTP_PASS", "secret")
    monkeypatch.setenv("DEFAULT_FROM_EMAIL", "no-reply@con101.test")
    monkeypatch.setenv(
        "SMTP_URL",
        f"smtp://con101:secret@127.0.0.1:{port}?from={quote('no-reply@con101.test', safe='')}",
    )
    capture.port = port
    capture.certfile = certfile
    try:
        yield capture
    finally:
        time.sleep(0.05)
        controller.stop()


@pytest.fixture()
def env(tmp_path, monkeypatch, smtp_server):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("AUTH_SECRET", "con101-test-secret-abcdefghijklmnopqrstuvwxyz-0123456789")
    monkeypatch.setenv("TIME_ZONE", "UTC")
    monkeypatch.setenv("PUBLIC_BASE_URL", "http://con101.test")
    monkeypatch.setenv("PLATFORM_ADMIN_EMAIL", "admin@example.com")
    monkeypatch.setenv("NOTIFY_CHANNEL", "smtp")
    monkeypatch.setenv("CHAT_TIMEOUT_SECONDS", "5")
    monkeypatch.delenv("NOTIFY_SMTP_FROM", raising=False)
    monkeypatch.delenv("EMAIL_PROVIDER", raising=False)
    monkeypatch.delenv("SENDGRID_API_KEY", raising=False)
    monkeypatch.delenv("AWS_REGION", raising=False)
    monkeypatch.delenv("KIMI_API_KEY", raising=False)
    monkeypatch.delenv("MOONSHOT_API_KEY", raising=False)
    return {"data_dir": data_dir, "smtp": smtp_server}


@pytest.fixture()
def client(env):
    with TestClient(app) as test_client:
        test_client.env = env
        test_client.smtp = env["smtp"]
        yield test_client


ADMIN_EMAIL = "admin@example.com"
ADMIN_PASSWORD = "Concrete!Pour2024"
ADMIN_NAME = "First Admin"
TENANT_NAME = "Cement Works"


def api_sign_in(client: TestClient, email: str = ADMIN_EMAIL, password: str = ADMIN_PASSWORD) -> dict:
    response = client.post("/api/auth/sign-in", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return response.json()


def auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}
