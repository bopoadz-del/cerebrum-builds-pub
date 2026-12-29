"""Test setup: a fresh DATA_DIR per test, in-process TestClient and a tiny real SMTP receiver."""

from __future__ import annotations

import os
import socket
import tempfile
import threading
import time
from pathlib import Path

import pytest


class _MiniSMTP:
    """A tiny SMTP receiver that accepts mail and keeps the raw messages for observation."""

    def __init__(self) -> None:
        self.messages: list[str] = []
        self.refuse = False
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(20)
        self.host, self.port = self._sock.getsockname()
        self._stop = False
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        while not self._stop:
            try:
                conn, _ = self._sock.accept()
            except OSError:
                break
            try:
                self._handle(conn)
            except Exception:
                pass
            finally:
                try:
                    conn.close()
                except Exception:
                    pass

    def _handle(self, conn: socket.socket) -> None:
        if self.refuse:
            return
        conn.settimeout(5)
        f = conn.makefile("rwb", buffering=0)
        f.write(b"220 localhost ESMTP\r\n")
        data_mode = False
        chunks: list[bytes] = []
        while True:
            line = f.readline()
            if not line:
                break
            if data_mode:
                if line in (b".\r\n", b".\n"):
                    raw = b"".join(chunks).decode("utf-8", "replace")
                    self.messages.append(raw.replace("\r\n..", "\r\n."))
                    chunks = []
                    data_mode = False
                    f.write(b"250 OK\r\n")
                else:
                    chunks.append(line)
                continue
            upper = line.decode("utf-8", "replace").strip().upper()
            if upper.startswith("EHLO") or upper.startswith("HELO"):
                f.write(b"250 localhost\r\n")
            elif upper.startswith("MAIL FROM") or upper.startswith("RCPT TO"):
                f.write(b"250 OK\r\n")
            elif upper.startswith("DATA"):
                data_mode = True
                f.write(b"354 End data with <CR><LF>.<CR><LF>\r\n")
            elif upper.startswith("QUIT"):
                f.write(b"221 Bye\r\n")
                break
            else:
                f.write(b"250 OK\r\n")

    def clear(self) -> None:
        self.messages.clear()

    def close(self) -> None:
        self._stop = True
        try:
            self._sock.close()
        except OSError:
            pass


SMTP = _MiniSMTP()

_INITIAL_DATA = tempfile.mkdtemp(prefix="con101_boot_")
os.environ["DATA_DIR"] = _INITIAL_DATA
os.environ["AUTH_SECRET"] = "test-auth-secret-0123456789abcdef0123456789"
os.environ["SITE_TIMEZONE"] = "UTC"
os.environ["PUBLIC_BASE_URL"] = "http://localhost:8000"
os.environ["FIRST_ADMIN_EMAIL"] = "admin@con101.test"
os.environ["FIRST_ADMIN_SETUP_CODE"] = "Zq7mV2xR9pL4tN8wK3bF6cH1jY5sD0aE2gU7iO4qX9rTm8Nv"
os.environ["AUDIT_SECRET"] = "test-audit-secret-0123456789abcdef"
os.environ["EMAIL_PROVIDER"] = "smtp"
os.environ["SMTP_HOST"] = SMTP.host
os.environ["SMTP_PORT"] = str(SMTP.port)
os.environ["SMTP_USER"] = ""
os.environ["SMTP_PASS"] = ""
os.environ["DEFAULT_FROM_EMAIL"] = "noreply@con101.test"

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app import db as dbmod  # noqa: E402
from app.adapters import audit as audit_adapter  # noqa: E402
from app.adapters import multi_tenant_rbac as rbac_adapter  # noqa: E402
from app.adapters import user_auth as auth_adapter  # noqa: E402

FIRST_ADMIN_EMAIL = os.environ["FIRST_ADMIN_EMAIL"]
FIRST_ADMIN_SETUP_CODE = os.environ["FIRST_ADMIN_SETUP_CODE"]
PASSWORD = "StrongPass!2026"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv("FIRST_ADMIN_EMAIL", FIRST_ADMIN_EMAIL)
    monkeypatch.setenv("FIRST_ADMIN_SETUP_CODE", FIRST_ADMIN_SETUP_CODE)
    monkeypatch.setenv("AUTH_SECRET", "test-auth-secret-0123456789abcdef0123456789")
    monkeypatch.setenv("SITE_TIMEZONE", "UTC")
    monkeypatch.setenv("PUBLIC_BASE_URL", "http://localhost:8000")
    monkeypatch.setenv("AUDIT_SECRET", "test-audit-secret-0123456789abcdef")
    dbmod.reset_db()
    auth_adapter.reset()
    rbac_adapter.reset()
    audit_adapter.reset()
    SMTP.clear()
    SMTP.refuse = False
    with TestClient(app) as c:
        yield c
