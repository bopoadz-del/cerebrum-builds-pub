"""Shared test fixtures: temporary HANDY_DATA_DIR, deploy settings, TestClient,
sign-up/sign-in helpers and a tiny real SMTP server for delivery tests."""

from __future__ import annotations

import socketserver
import threading
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app import config
from app.main import app

TEST_PASSWORD = "T3stOnly-Passw0rd!"


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("HANDY_DATA_DIR", str(tmp_path / "handy-data"))
    monkeypatch.setenv("HANDY_SECRET_KEY", "test-secret-key-handy-0123456789")
    monkeypatch.setenv("HANDY_TIMEZONE", "Asia/Dubai")
    monkeypatch.setenv("PLATFORM_COUNTRY", "AE")
    monkeypatch.setenv("PLATFORM_CURRENCY", "AED")
    monkeypatch.setenv("PLATFORM_TAX_RATE", "0.05")
    monkeypatch.setenv("PLATFORM_RATE_PLATFORM_FEE", "0.05")
    monkeypatch.delenv("HANDY_EMAIL_FROM", raising=False)
    monkeypatch.delenv("SMTP_URL", raising=False)
    monkeypatch.delenv("SMTP_PASS", raising=False)
    return tmp_path


@pytest.fixture
def client(env):
    with TestClient(app) as test_client:
        yield test_client


def signup(client, email, roles, full_name=None, password=TEST_PASSWORD):
    return client.post("/v1/auth/signup", json={
        "email": email,
        "password": password,
        "full_name": full_name or email.split("@")[0].replace(".", " ").title(),
        "roles": roles,
    })


def auth_headers(client, email, password=TEST_PASSWORD):
    response = client.post("/v1/auth/signin", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def future_date(days=7):
    return (config.local_today() + timedelta(days=days)).isoformat()


def job_payload(**overrides):
    payload = {
        "trade_category": "plumbing",
        "description": "Leaking kitchen sink",
        "location_text": "Dubai Marina",
        "latitude": 25.0805,
        "longitude": 55.1403,
        "preferred_date": future_date(),
        "budget_aed": 500.0,
        "currency": "AED",
        "tax_inclusive": False,
    }
    payload.update(overrides)
    return payload


def setup_actors(client):
    """First user (admin), then a customer and a contractor, all signed in."""
    admin = signup(client, "admin@handy.ae", ["admin"], "Platform Admin")
    assert admin.status_code == 200, admin.text
    customer = signup(client, "customer@handy.ae", ["customer"], "Customer One")
    assert customer.status_code == 200, customer.text
    contractor = signup(client, "contractor@handy.ae", ["contractor"], "Contractor One")
    assert contractor.status_code == 200, contractor.text
    return {
        "admin_email": "admin@handy.ae",
        "customer_email": "customer@handy.ae",
        "contractor_email": "contractor@handy.ae",
        "admin_id": admin.json()["user_id"],
        "customer_id": customer.json()["user_id"],
        "contractor_id": contractor.json()["user_id"],
        "admin": auth_headers(client, "admin@handy.ae"),
        "customer": auth_headers(client, "customer@handy.ae"),
        "contractor": auth_headers(client, "contractor@handy.ae"),
    }


# ---- a minimal real SMTP server (receives messages, observed at the far end) ----

class _SmtpHandler(socketserver.StreamRequestHandler):
    def handle(self):
        self.wfile.write(b"220 handy-test-smtp ESMTP\r\n")
        record = {"from": None, "to": [], "data": ""}
        while True:
            line = self.rfile.readline()
            if not line:
                break
            text = line.decode("utf-8", errors="replace").rstrip("\r\n")
            upper = text.upper()
            if upper.startswith("EHLO") or upper.startswith("HELO"):
                self.wfile.write(b"250 handy-test-smtp\r\n")
            elif upper.startswith("MAIL FROM"):
                record["from"] = text.split(":", 1)[1].strip() if ":" in text else text
                self.wfile.write(b"250 OK\r\n")
            elif upper.startswith("RCPT TO"):
                record["to"].append(text.split(":", 1)[1].strip() if ":" in text else text)
                self.wfile.write(b"250 OK\r\n")
            elif upper.startswith("DATA"):
                self.wfile.write(b"354 End data with <CR><LF>.<CR><LF>\r\n")
                chunks = []
                while True:
                    data_line = self.rfile.readline()
                    if not data_line:
                        break
                    if data_line in (b".\r\n", b".\n"):
                        break
                    chunks.append(data_line)
                record["data"] = b"".join(chunks).decode("utf-8", errors="replace")
                self.server.messages.append(dict(record))
                self.wfile.write(b"250 OK queued\r\n")
            elif upper.startswith("QUIT"):
                self.wfile.write(b"221 Bye\r\n")
                break
            else:
                self.wfile.write(b"250 OK\r\n")


class _SmtpServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, address):
        super().__init__(address, _SmtpHandler)
        self.messages = []


@pytest.fixture
def smtp_server(monkeypatch):
    server = _SmtpServer(("127.0.0.1", 0))
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("SMTP_URL", f"smtp://127.0.0.1:{port}")
    monkeypatch.setenv("SMTP_PASS", "test-smtp-pass")
    monkeypatch.setenv("HANDY_EMAIL_FROM", "no-reply@handy.ae")
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
