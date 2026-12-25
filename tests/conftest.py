"""Test harness for Fleet101.

Before the product is imported, this sets a fresh per-test DATA_DIR (done in the fx fixture
too), the required deploy settings, and starts a TLS-capable in-process local SMTP sink
(aiosmtpd) whose self-signed certificate is trusted through SSL_CERT_FILE, so both the
notification block and the email block deliver real messages that the tests observe. The
first administrator is registered and signed in through the product's own routes.
"""

from __future__ import annotations

import atexit
import datetime
import ipaddress
import json
import os
import shutil
import socket
import ssl
import tempfile
import threading
import time
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from aiosmtpd.controller import Controller

# ---------------------------------------------------------------- local SMTP sink

OWNER_EMAIL = "owner@fleet101.example"
OWNER_PASSWORD = "Str0ngPass!23"
TEST_SECRET = "Fleet101TestSecret_9f8a7b6c5d4e3f2g1h0i9j8k"


class Mailbox:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.messages: list[dict] = []

    def add(self, mail_from: str, rcpt_tos: list[str], content: bytes) -> None:
        with self.lock:
            self.messages.append({
                "from": mail_from, "to": list(rcpt_tos), "content": content,
                "raw": content.decode("utf-8", "replace"),
            })

    def clear(self) -> None:
        with self.lock:
            self.messages.clear()

    def snapshot(self) -> list[dict]:
        with self.lock:
            return list(self.messages)


class SinkHandler:
    def __init__(self, mailbox: Mailbox) -> None:
        self.mailbox = mailbox

    async def handle_DATA(self, server, session, envelope):
        self.mailbox.add(envelope.mail_from, envelope.rcpt_tos, envelope.content)
        return "250 Message accepted for delivery"


def _free_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _make_cert(folder: Path) -> tuple[Path, ssl.SSLContext]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=10))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    cert_path = folder / "smtp-cert.pem"
    key_path = folder / "smtp-key.pem"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()))
    server_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_ctx.load_cert_chain(str(cert_path), str(key_path))
    return cert_path, server_ctx


class LocalSink:
    def __init__(self) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="fleet101_smtp_"))
        self.mailbox = Mailbox()
        self.handler = SinkHandler(self.mailbox)
        self.cert_path, self.tls_context = _make_cert(self.dir)
        self.port = _free_port()
        self.controller: Controller | None = None
        self.start()

    def start(self) -> None:
        if self.controller is not None:
            return
        self.controller = Controller(self.handler, hostname="127.0.0.1", port=self.port, tls_context=self.tls_context)
        self.controller.start()

    def stop(self) -> None:
        if self.controller is not None:
            try:
                self.controller.stop()
            finally:
                self.controller = None

    def close(self) -> None:
        self.stop()
        shutil.rmtree(self.dir, ignore_errors=True)


SINK = LocalSink()
atexit.register(SINK.close)


def _base_env() -> None:
    os.environ.pop("DATABASE_URL", None)
    os.environ["AUTH_SECRET"] = TEST_SECRET
    os.environ["FLEET101_FIRST_ADMIN_EMAIL"] = OWNER_EMAIL
    os.environ["FLEET101_TIMEZONE"] = "Australia/Sydney"
    os.environ["FLEET101_OVERDUE_GRACE_HOURS"] = "24"
    os.environ["PLATFORM_COUNTRY"] = "AU"
    os.environ["PLATFORM_CURRENCY"] = "AUD"
    os.environ["PLATFORM_TAX_RATE"] = "0.10"
    os.environ["EMAIL_PROVIDER"] = "smtp"
    os.environ["SMTP_HOST"] = "127.0.0.1"
    os.environ["SMTP_PORT"] = str(SINK.port)
    os.environ["SMTP_USER"] = ""
    os.environ["SMTP_PASS"] = ""
    os.environ["DEFAULT_FROM_EMAIL"] = "no-reply@fleet101.example"
    os.environ["SMTP_URL"] = f"smtp://127.0.0.1:{SINK.port}"
    os.environ["SSL_CERT_FILE"] = str(SINK.cert_path)
    for key in ("SENDGRID_API_KEY", "AWS_REGION", "KIMI_API_KEY", "KIMI_BASE_URL", "MOONSHOT_API_KEY", "MOONSHOT_BASE_URL"):
        os.environ.pop(key, None)


_base_env()
os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="fleet101_data_boot_")


def wait_until(predicate, timeout: float = 6.0, interval: float = 0.05):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = predicate()
        if last:
            return last
        time.sleep(interval)
    return last


def wait_for_mail(predicate, timeout: float = 6.0):
    def check():
        for msg in SINK.mailbox.snapshot():
            if predicate(msg):
                return msg
        return None
    return wait_until(check, timeout=timeout)


class Api:
    """Small wrapper around TestClient with header helpers."""

    def __init__(self, client) -> None:
        self.client = client

    def request(self, method: str, path: str, token: str | None = None, headers: dict | None = None, **kwargs):
        final_headers = dict(headers or {})
        if token:
            final_headers["Authorization"] = "Bearer " + token
        return self.client.request(method, path, headers=final_headers, **kwargs)

    def get(self, path, token=None, **kw):
        return self.request("GET", path, token, **kw)

    def post(self, path, token=None, body=None, **kw):
        if body is not None:
            kw["json"] = body
        return self.request("POST", path, token, **kw)

    def patch(self, path, token=None, body=None, **kw):
        if body is not None:
            kw["json"] = body
        return self.request("PATCH", path, token, **kw)

    def put(self, path, token=None, body=None, **kw):
        if body is not None:
            kw["json"] = body
        return self.request("PUT", path, token, **kw)

    def delete(self, path, token=None, **kw):
        return self.request("DELETE", path, token, **kw)


@pytest.fixture()
def fresh_env():
    """Fresh DATA_DIR and store for one test; resets mailbox and chat/model settings."""
    old_data_dir = os.environ.get("DATA_DIR")
    old_db = os.environ.pop("DATABASE_URL", None)
    data_dir = tempfile.mkdtemp(prefix="fleet101_test_")
    os.environ["DATA_DIR"] = data_dir
    _base_env()
    SINK.mailbox.clear()
    SINK.start()
    # Reset cached singletons whose setting changed (db/auth/access/audit caches key on url).
    yield data_dir
    SINK.start()
    SINK.mailbox.clear()
    os.environ["DATA_DIR"] = old_data_dir or data_dir
    if old_db is not None:
        os.environ["DATABASE_URL"] = old_db
    else:
        os.environ.pop("DATABASE_URL", None)
    _base_env()
    shutil.rmtree(data_dir, ignore_errors=True)


@pytest.fixture()
def app_client(fresh_env):
    from fastapi.testclient import TestClient
    import app.main as main
    client = TestClient(main.app)
    return Api(client)


def register_owner_and_login(api: Api, email: str = OWNER_EMAIL, password: str = OWNER_PASSWORD, name: str = "Owner One"):
    r = api.post("/auth/register", body={"email": email, "password": password, "name": name})
    assert r.status_code == 200, r.text
    owner = r.json()
    login = api.post("/auth/login", body={"email": email, "password": password})
    assert login.status_code == 200, login.text
    tokens = login.json()
    return {"owner": owner, "token": tokens["access_token"], "refresh": tokens["refresh_token"], "user_id": owner["id"], "tenant": owner["customer_id"]}


@pytest.fixture()
def owner(app_client):
    return register_owner_and_login(app_client)


def create_and_login_renter(api: Api, owner_token: str, *, email: str, password: str = "RenterPass!23",
                            name: str = "Renter One", company_name: str = "Renter Co",
                            phone: str = "+61290000000", address: str = "1 George St, Sydney NSW 2000"):
    r = api.post("/renters", owner_token, body={
        "email": email, "password": password, "name": name, "company_name": company_name,
        "phone": phone, "address": address,
    })
    assert r.status_code == 200, r.text
    renter = r.json()
    login = api.post("/auth/login", body={"email": email, "password": password})
    assert login.status_code == 200, login.text
    tokens = login.json()
    return {"renter": renter, "token": tokens["access_token"], "headers": {"Authorization": "Bearer " + tokens["access_token"]},
            "user_id": renter["id"], "id": renter["id"]}


@pytest.fixture()
def renter(app_client, owner):
    return create_and_login_renter(app_client, owner["token"], email="renter@example.com")


@pytest.fixture()
def owner_headers(owner):
    return {"Authorization": "Bearer " + owner["token"]}


@pytest.fixture()
def renter_headers(renter):
    return {"Authorization": "Bearer " + renter["token"]}


@pytest.fixture()
def add_renter(app_client, owner):
    def _make(email: str, **kwargs):
        return create_and_login_renter(app_client, owner["token"], email=email, **kwargs)
    return _make


def mail_text(msg: dict) -> str:
    """Decoded plain-text body of a captured message."""
    from email import policy
    from email.parser import BytesParser
    parsed = BytesParser(policy=policy.default).parsebytes(msg["content"])
    if parsed.is_multipart():
        for part in parsed.walk():
            if part.get_content_type() == "text/plain":
                return part.get_content()
        return ""
    return parsed.get_content()


def make_machine(api: Api, token: str, fleet_ref: str = "EX-05-001", machine_class: str = "excavator",
                 size: float = 5, hour_meter: float = 1200.5, home_yard: str = "Sydney Yard"):
    r = api.post("/machines", token, body={
        "fleet_ref": fleet_ref, "machine_class": machine_class, "size_tonnes": size,
        "hour_meter": hour_meter, "home_yard": home_yard,
    })
    assert r.status_code == 200, r.text
    return r.json()


def make_rate(api: Api, token: str, machine_class: str = "excavator", effective_from: str = "2024-01-01",
              hourly: float = 120, daily: float = 700, weekly: float = 3500):
    r = api.post("/rates", token, body={
        "machine_class": machine_class, "hourly_rate": hourly, "daily_rate": daily,
        "weekly_rate": weekly, "effective_from": effective_from,
    })
    assert r.status_code == 200, r.text
    return r.json()


def propose_contract(api: Api, token: str, renter_id: str, machine_id: int, contract_number: str = "C-2024-001",
                     rate_basis: str = "daily", hire_start: str = "2024-03-01", hire_end: str = "2024-03-08",
                     site_name: str = "North Shore Project", terms: str = "Dry hire, fuel included."):
    r = api.post("/contracts", token, body={
        "contract_number": contract_number, "renter_id": renter_id, "machine_id": machine_id,
        "rate_basis": rate_basis, "hire_start": hire_start, "hire_end": hire_end,
        "site_name": site_name, "terms": terms,
    })
    assert r.status_code == 200, r.text
    return r.json()
