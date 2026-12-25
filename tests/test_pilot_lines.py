import socket
import socketserver
import threading
import time
import warnings

import pytest
from fastapi.testclient import TestClient

warnings.filterwarnings("ignore")
SECRET = "T3st-S3cret-Key-0123456789-abcdefghijklmnop"


def configure(monkeypatch, data_dir, **extra):
    values = {
        "DATA_DIR": str(data_dir), "DATABASE_URL": "", "AUTH_SECRET": SECRET,
        "FIRST_ADMIN_EMAIL": "admin@example.ae", "FIRST_ADMIN_PASSWORD": "StrongPass123!",
        "FIRST_ADMIN_NAME": "Office Admin", "OFFICE_ALERT_EMAIL": "admin@example.ae",
        "PLATFORM_COUNTRY": "AE", "PLATFORM_CURRENCY": "AED", "PLATFORM_TAX_RATE": "0.05",
        "PLATFORM_TIME_ZONE": "Asia/Dubai", "STOCK_COVER_LOW_DAYS": "30",
        "STOCK_COUNT_DIFF_PERCENT": "10", "WORK_ORDER_SILENCE_DAYS": "3",
        "WORKER_INTERVAL_SECONDS": "3600", "EMAIL_PROVIDER": "", "SMTP_HOST": "",
        "SMTP_PORT": "", "SMTP_USER": "", "SMTP_PASS": "", "SMTP_URL": "",
        "SENDGRID_API_KEY": "", "AWS_REGION": "", "DEFAULT_FROM_EMAIL": "",
    }
    values.update(extra)
    for k, v in values.items():
        monkeypatch.setenv(k, v)


@pytest.fixture
def client(tmp_path, monkeypatch):
    configure(monkeypatch, tmp_path / "data")
    from app.adapters import database_adapter as db
    db.reset_caches()
    from app.main import app
    with TestClient(app) as c:
        yield c
    db.reset_caches()


def admin(client):
    r = client.post("/users", json={
        "email": "admin@example.ae", "password": "StrongPass123!",
        "name": "Office Admin", "role": "office_manager", "idempotency_key": "boot-1",
    })
    assert r.status_code == 200, r.text
    login = client.post("/auth/login", json={"email": "admin@example.ae", "password": "StrongPass123!"})
    assert login.status_code == 200, login.text
    return {"Authorization": "Bearer " + login.json()["access_token"]}, login.json()


def owner_building(client, headers, code="BLD-01", owner_key="owner-1", building_key="bldg-1"):
    owner = client.post("/owners", headers=headers, json={
        "name": "Al Noor Properties", "contact_email": "owner@alnoor.ae",
        "idempotency_key": owner_key,
    })
    assert owner.status_code == 200, owner.text
    building = client.post("/buildings", headers=headers, json={
        "owner_id": owner.json()["id"], "name": "Al Noor Tower", "code": code,
        "address": "Sheikh Zayed Road, Dubai", "units": 24, "floors": 12,
        "idempotency_key": building_key,
    })
    assert building.status_code == 200, building.text
    return owner.json(), building.json()


def test_required_field_and_fixed_set_are_422_naming_the_field(client):
    headers, _ = admin(client)
    owner, building = owner_building(client, headers)
    missing = client.post("/work-orders", headers=headers, json={
        "building_id": building["id"], "work_order_no": "WO-1001", "title": "AC not cooling",
        "priority": "high", "reported_on": "2025-01-10", "idempotency_key": "wo-missing",
    })
    assert missing.status_code == 422
    assert missing.json().get("field") == "description"
    bad_priority = client.post("/work-orders", headers=headers, json={
        "building_id": building["id"], "work_order_no": "WO-1002", "title": "AC not cooling",
        "description": "Chiller alarm", "priority": "critical", "reported_on": "2025-01-10",
        "idempotency_key": "wo-bad-priority",
    })
    assert bad_priority.status_code == 422 and bad_priority.json().get("field") == "priority"
    # Partial record was not stored.
    assert client.get("/work-orders", headers=headers).json()["count"] == 0
    bad_kind = client.post("/notifications", headers=headers, json={
        "recipient_user_id": "someone", "kind": "not_a_kind", "subject": "x", "message": "y",
        "idempotency_key": "notif-bad",
    })
    assert bad_kind.status_code == 422 and bad_kind.json().get("field") == "kind"


def test_unauthenticated_route_is_401_while_declared_open_routes_work(client):
    for method, path in [("GET", "/owners"), ("GET", "/buildings"), ("GET", "/work-orders"), ("POST", "/owners")]:
        r = client.request(method, path, json={} if method == "POST" else None)
        assert r.status_code == 401, (path, r.status_code, r.text)
    assert client.get("/health").status_code == 200
    assert client.get("/").status_code == 200
    assert client.get("/v1/capabilities").status_code == 200


def _smtp_server():
    messages = []

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            self.wfile.write(b"220 localhost ESMTP\r\n")
            rcpt = []
            while True:
                line = self.rfile.readline()
                if not line:
                    break
                text = line.decode("utf-8", "replace").strip()
                upper = text.upper()
                if upper.startswith("EHLO"):
                    self.wfile.write(b"250-localhost\r\n250 OK\r\n")
                elif upper.startswith("HELO"):
                    self.wfile.write(b"250 OK\r\n")
                elif upper.startswith("MAIL FROM"):
                    self.wfile.write(b"250 OK\r\n")
                elif upper.startswith("RCPT TO"):
                    rcpt.append(text)
                    self.wfile.write(b"250 OK\r\n")
                elif upper.startswith("DATA"):
                    self.wfile.write(b"354 End data with <CR><LF>.<CR><LF>\r\n")
                    data_lines = []
                    while True:
                        d = self.rfile.readline()
                        if not d or d in (b".\r\n", b".\n"):
                            break
                        data_lines.append(d)
                    messages.append({"data": b"".join(data_lines).decode("utf-8", "replace"), "rcpt": list(rcpt)})
                    self.wfile.write(b"250 OK\r\n")
                elif upper.startswith("QUIT"):
                    self.wfile.write(b"221 Bye\r\n")
                    break
                else:
                    self.wfile.write(b"250 OK\r\n")

    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port, messages


def test_notification_delivered_at_provider_boundary_and_idempotent(client, monkeypatch):
    server, port, messages = _smtp_server()
    try:
        monkeypatch.setenv("EMAIL_PROVIDER", "smtp")
        monkeypatch.setenv("SMTP_HOST", "127.0.0.1")
        monkeypatch.setenv("SMTP_PORT", str(port))
        monkeypatch.setenv("SMTP_USER", "")
        monkeypatch.setenv("SMTP_PASS", "")
        monkeypatch.setenv("DEFAULT_FROM_EMAIL", "no-reply@example.ae")
        headers, login = admin(client)
        payload = {
            "recipient_user_id": login["user_id"], "kind": "work_order_assigned",
            "subject": "Work order assigned", "message": "You have been assigned work order WO-1001",
            "idempotency_key": "notify-1",
        }
        r = client.post("/notifications", headers=headers, json=payload)
        assert r.status_code == 200, r.text
        body = r.json()
        # Store-first: the request returns the stored notice at once; the worker delivers.
        assert body["sent"] is False and body["status"] == "queued" and body["notification_id"]
        assert body["message_id"] == "" and body["channel"] == "smtp"
        # Idempotent repeat: same notification and no second delivery.
        r2 = client.post("/notifications", headers=headers, json=payload)
        assert r2.status_code == 200 and r2.json()["notification_id"] == body["notification_id"]
        # The in-process worker (woken by the store) delivers to the real SMTP sink.
        deadline = time.time() + 5
        while not messages and time.time() < deadline:
            time.sleep(0.05)
        assert len(messages) == 1
        held = messages[0]
        assert any("admin@example.ae" in x for x in held["rcpt"])
        assert "You have been assigned work order WO-1001" in held["data"]
        deadline = time.time() + 3
        stored = None
        while time.time() < deadline:
            notices = client.get("/notifications", headers=headers).json()["notifications"]
            stored = [n for n in notices if n["id"] == body["notification_id"]][0]
            if stored["status"] == "sent":
                break
            time.sleep(0.05)
        assert stored["sent"] is True and stored["status"] == "sent"
        # A worker pass never resends what was already delivered.
        worker = client.post("/worker/run", headers=headers)
        assert worker.status_code == 200 and worker.json()["notifications_sent"] == 0
        time.sleep(0.2)
        assert len(messages) == 1
    finally:
        server.shutdown()
        server.server_close()


def test_duplicate_reference_refused_naming_field(client):
    headers, _ = admin(client)
    owner, building = owner_building(client, headers, code="BLD-01")
    dup_building = client.post("/buildings", headers=headers, json={
        "owner_id": owner["id"], "name": "Second Tower", "code": "BLD-01",
        "address": "Dubai", "idempotency_key": "bldg-dup",
    })
    assert dup_building.status_code == 422 and dup_building.json().get("field") == "code"
    wo = client.post("/work-orders", headers=headers, json={
        "building_id": building["id"], "work_order_no": "WO-1001", "title": "AC not cooling",
        "description": "Chiller alarm", "priority": "high", "reported_on": "2025-01-10",
        "idempotency_key": "wo-1",
    })
    assert wo.status_code == 200, wo.text
    dup_wo = client.post("/work-orders", headers=headers, json={
        "building_id": building["id"], "work_order_no": "WO-1001", "title": "Other fault",
        "description": "Other", "priority": "low", "reported_on": "2025-01-11",
        "idempotency_key": "wo-2",
    })
    assert dup_wo.status_code == 422 and dup_wo.json().get("field") == "work_order_no"
    inv_req = {
        "owner_id": owner["id"], "building_id": building["id"], "invoice_no": "INV-1001",
        "period_start": "2025-01-01", "period_end": "2025-01-31",
        "line_description": "January maintenance", "line_amount": 1000.0,
    }
    inv = client.post("/invoices", headers=headers, json={**inv_req, "idempotency_key": "inv-1"})
    assert inv.status_code == 200, inv.text
    dup_inv = client.post("/invoices", headers=headers, json={**inv_req, "idempotency_key": "inv-2"})
    assert dup_inv.status_code == 422 and dup_inv.json().get("field") == "invoice_no"


def test_password_lengths_and_change_ends_other_sessions(client):
    headers, login = admin(client)
    # Second sign-in of the same person; changing the password ends it.
    other = client.post("/auth/login", json={"email": "admin@example.ae", "password": "StrongPass123!"})
    assert other.status_code == 200
    other_headers = {"Authorization": "Bearer " + other.json()["access_token"]}
    short = client.post("/auth/change-password", headers=headers, json={
        "old_password": "StrongPass123!", "new_password": "short",
    })
    assert short.status_code == 422
    assert "8" in (short.json().get("message") or "") and short.json().get("field") == "new_password"
    long_pass = "A1b2" * 30
    long = client.post("/auth/change-password", headers=headers, json={
        "old_password": "StrongPass123!", "new_password": long_pass,
    })
    assert long.status_code == 422
    assert "too long" in (long.json().get("message") or "").lower()
    changed = client.post("/auth/change-password", headers=headers, json={
        "old_password": "StrongPass123!", "new_password": "StrongPass456!",
    })
    assert changed.status_code == 200, changed.text
    assert changed.json()["changed"] is True and changed.json()["ended_sessions"] >= 1
    assert client.get("/owners", headers=other_headers).status_code == 401
    assert client.get("/owners", headers=headers).status_code == 200
    assert client.post("/auth/login", json={"email": "admin@example.ae", "password": "StrongPass456!"}).status_code == 200


def test_password_reset_link_uses_public_base_url_and_completes_once(client, monkeypatch):
    import re
    server, port, messages = _smtp_server()
    try:
        monkeypatch.setenv("EMAIL_PROVIDER", "smtp")
        monkeypatch.setenv("SMTP_HOST", "127.0.0.1")
        monkeypatch.setenv("SMTP_PORT", str(port))
        monkeypatch.setenv("SMTP_USER", "")
        monkeypatch.setenv("SMTP_PASS", "")
        monkeypatch.setenv("DEFAULT_FROM_EMAIL", "no-reply@example.ae")
        monkeypatch.setenv("PUBLIC_BASE_URL", "https://maintenance.example.ae/")
        headers, login = admin(client)
        other = client.post("/auth/login", json={"email": "admin@example.ae", "password": "StrongPass123!"})
        other_headers = {"Authorization": "Bearer " + other.json()["access_token"]}
        forgot = client.post("/auth/forgot-password", json={"email": "admin@example.ae"})
        assert forgot.status_code == 200, forgot.text
        assert "reset_token" not in forgot.text and "token" not in forgot.json()
        deadline = time.time() + 3
        while not messages and time.time() < deadline:
            time.sleep(0.05)
        assert messages, "the one-time reset link e-mail was not delivered"
        import email as email_mod
        parsed_mail = email_mod.message_from_string(messages[0]["data"])
        payload = parsed_mail.get_payload(decode=True).decode("utf-8", "replace")
        assert "https://maintenance.example.ae/?reset_token=" in payload
        token = re.search(r"reset_token=([A-Za-z0-9_\-%.]+)", payload).group(1)
        assert token not in forgot.text
        # The token works once through the reset-completion route, sets the password and ends sessions.
        missing = client.post("/auth/reset-password", json={"new_password": "AnotherPass789!"})
        assert missing.status_code == 422 and missing.json().get("field") == "token"
        done = client.post("/auth/reset-password", json={"token": token, "new_password": "ResetPass789!"})
        assert done.status_code == 200, done.text
        assert done.json()["changed"] is True and done.json()["ended_sessions"] >= 1
        assert "token" not in done.json()
        assert client.get("/owners", headers=headers).status_code == 401
        assert client.get("/owners", headers=other_headers).status_code == 401
        assert client.post("/auth/login", json={"email": "admin@example.ae", "password": "StrongPass123!"}).status_code == 401
        assert client.post("/auth/login", json={"email": "admin@example.ae", "password": "ResetPass789!"}).status_code == 200
        again = client.post("/auth/reset-password", json={"token": token, "new_password": "ThirdPass789!"})
        assert again.status_code in (400, 401, 403, 422)
    finally:
        server.shutdown()
        server.server_close()
