import socketserver
import threading
import time
import warnings
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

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
                elif upper.startswith("HELO") or upper.startswith("MAIL FROM"):
                    self.wfile.write(b"250 OK\r\n")
                elif upper.startswith("RCPT TO"):
                    rcpt.append(text)
                    self.wfile.write(b"250 OK\r\n")
                elif upper.startswith("DATA"):
                    self.wfile.write(b"354 End data\r\n")
                    lines = []
                    while True:
                        d = self.rfile.readline()
                        if not d or d in (b".\r\n", b".\n"):
                            break
                        lines.append(d)
                    messages.append({"data": b"".join(lines).decode("utf-8", "replace"), "rcpt": list(rcpt)})
                    self.wfile.write(b"250 OK\r\n")
                elif upper.startswith("QUIT"):
                    self.wfile.write(b"221 Bye\r\n")
                    break
                else:
                    self.wfile.write(b"250 OK\r\n")

    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, port, messages


def test_low_stock_once_per_crossing_and_cover_and_budget_alerts(client):
    headers, login = admin(client)
    today = datetime.now(ZoneInfo("Asia/Dubai")).date()
    period = today.strftime("%Y-%m")
    owner = client.post("/owners", headers=headers, json={
        "name": "Al Noor Properties", "contact_email": "owner@alnoor.ae", "idempotency_key": "owner-1",
    }).json()
    building = client.post("/buildings", headers=headers, json={
        "owner_id": owner["id"], "name": "Al Noor Tower", "code": "BLD-01",
        "address": "Dubai", "idempotency_key": "bldg-1",
    }).json()
    contractor = client.post("/contractors", headers=headers, json={
        "name": "CoolFix Contracting LLC", "contact_email": "ops@coolfix.ae",
        "trade_licence_no": "DED-112233", "idempotency_key": "contractor-1",
    }).json()
    valid_from = (today - timedelta(days=30)).isoformat()
    valid_to = (today + timedelta(days=5)).isoformat()
    cover = client.post(f"/contractors/{contractor['id']}/covers", headers=headers,
        files={"file": ("policy.pdf", b"PDF sample policy", "application/pdf")},
        data={"kind": "Public Liability Insurance", "issuer": "Orient Insurance",
              "number": "POL-2025-001", "insured": "CoolFix Contracting LLC", "sum": "1000000",
              "currency": "AED", "valid_from": valid_from, "valid_to": valid_to,
              "idempotency_key": "cover-1"})
    assert cover.status_code == 200, cover.text
    assert cover.json()["status"] == "in_force"

    wo = client.post("/work-orders", headers=headers, json={
        "building_id": building["id"], "work_order_no": "WO-1001", "title": "AC not cooling",
        "description": "Chiller alarm", "priority": "high", "reported_on": today.isoformat(),
        "idempotency_key": "wo-1",
    }).json()
    part = client.post("/parts", headers=headers, json={
        "code": "FILTER-01", "name": "AC Filter", "unit": "pcs", "idempotency_key": "part-1",
    }).json()
    store = client.post("/stores", headers=headers, json={
        "name": "Main Store", "code": "STORE-1", "idempotency_key": "store-1",
    }).json()
    client.post("/stock/levels", headers=headers, json={
        "part_id": part["id"], "store_id": store["id"], "on_hand": 10, "reorder_point": 5,
        "safety_stock": 2, "idempotency_key": "level-1",
    })
    # Crossing the reorder point raises one notice.
    issue1 = client.post("/stock/issues", headers=headers, json={
        "part_id": part["id"], "store_id": store["id"], "work_order_id": wo["id"],
        "quantity": 6, "reason": "Used", "idempotency_key": "issue-1",
    })
    assert issue1.status_code == 200 and issue1.json()["on_hand"] == 4
    client.post("/stock/issues", headers=headers, json={
        "part_id": part["id"], "store_id": store["id"], "work_order_id": wo["id"],
        "quantity": 6, "reason": "Used", "idempotency_key": "issue-1",
    })
    notices = client.get("/notifications", headers=headers).json()["notifications"]
    assert len([n for n in notices if n["kind"] == "low_stock"]) == 1
    # Replenish above the reorder point, then cross again: a second notice is raised.
    client.post("/stock/returns", headers=headers, json={
        "part_id": part["id"], "store_id": store["id"], "work_order_id": wo["id"],
        "quantity": 2, "reason": "Unused", "idempotency_key": "return-1",
    })
    client.post("/stock/issues", headers=headers, json={
        "part_id": part["id"], "store_id": store["id"], "work_order_id": wo["id"],
        "quantity": 1, "reason": "Used", "idempotency_key": "issue-2",
    })
    notices = client.get("/notifications", headers=headers).json()["notifications"]
    assert len([n for n in notices if n["kind"] == "low_stock"]) == 2

    # Cover expiry alert to held office and contractor recipients.
    run = client.post("/alerts/run", headers=headers, json={"within_days": 30, "period": period})
    assert run.status_code == 200, run.text
    run_body = run.json()
    assert run_body["alerts_raised"] >= 2
    assert any(a["kind"] == "contractor_cover_expiring" for a in run_body["alerts"])
    recipients = {a["recipient_email"] for a in run_body["alerts"]}
    assert "admin@example.ae" in recipients

    # Budget overrun alert: budget 100, actual 200, threshold 10%.
    budget_csv = f"building_code,cost_code,period,amount,currency\nBLD-01,ELEC,{period},100.00,AED\n".encode()
    cost_csv = f"building_code,cost_code,period,amount,currency\nBLD-01,ELEC,{period},200.00,AED\n".encode()
    common = {"building_column": "building_code", "cost_code_column": "cost_code",
              "period_column": "period", "amount_column": "amount", "currency_column": "currency"}
    assert client.post("/imports/budgets", headers=headers,
        files={"file": ("budget.csv", budget_csv, "text/csv")},
        data={**common, "source": "budget", "idempotency_key": "budget-1"}).status_code == 200
    assert client.post("/imports/costs", headers=headers,
        files={"file": ("costs.csv", cost_csv, "text/csv")},
        data={**common, "source": "costs", "idempotency_key": "cost-1"}).status_code == 200
    overrun = client.post("/budget-alerts/check", headers=headers, json={"period": period, "threshold_percent": 10})
    assert overrun.status_code == 200, overrun.text
    assert overrun.json()["alerts_raised"] >= 1
    assert any(b["building_code"] == "BLD-01" for b in overrun.json()["over_budget"])
    notices = client.get("/notifications", headers=headers).json()["notifications"]
    assert any(n["kind"] == "budget_overrun" for n in notices)


def test_outbox_retry_by_worker_without_duplicate_delivery(client, monkeypatch):
    server, port, messages = _smtp_server()
    try:
        headers, login = admin(client)
        # No provider configured yet: the notice is stored and marked failed with its real state.
        payload = {
            "recipient_user_id": login["user_id"], "kind": "work_order_completed",
            "subject": "Retry me later", "message": "The provider was not configured yet",
            "idempotency_key": "manual-retry-1",
        }
        first = client.post("/notifications", headers=headers, json=payload)
        assert first.status_code == 200, first.text
        # Stored first and answered at once; the worker alone attempts delivery.
        assert first.json()["sent"] is False and first.json()["status"] == "queued"
        notification_id = first.json()["notification_id"]
        # Let the woken worker make its first pass while no provider is configured:
        # the stored notice is marked failed with the real reason and stays open.
        deadline = time.time() + 3
        while time.time() < deadline:
            notices = client.get("/notifications", headers=headers).json()["notifications"]
            stored = [n for n in notices if n["id"] == notification_id][0]
            if stored["status"] == "failed":
                break
            time.sleep(0.05)
        assert stored["status"] == "failed" and stored["sent"] is False

        # Configure the provider and run one worker cycle: the stored notice is delivered.
        monkeypatch.setenv("EMAIL_PROVIDER", "smtp")
        monkeypatch.setenv("SMTP_HOST", "127.0.0.1")
        monkeypatch.setenv("SMTP_PORT", str(port))
        monkeypatch.setenv("SMTP_USER", "")
        monkeypatch.setenv("SMTP_PASS", "")
        monkeypatch.setenv("DEFAULT_FROM_EMAIL", "no-reply@example.ae")
        worker = client.post("/worker/run", headers=headers)
        assert worker.status_code == 200, worker.text
        deadline = time.time() + 3
        while not messages and time.time() < deadline:
            time.sleep(0.05)
        assert any("Retry me later" in m["data"] for m in messages)
        sent_count = len(messages)
        notices = client.get("/notifications", headers=headers).json()["notifications"]
        stored = [n for n in notices if n["id"] == notification_id][0]
        assert stored["sent"] is True and stored["status"] == "sent"
        # A second worker cycle never resends what was already delivered.
        worker2 = client.post("/worker/run", headers=headers)
        assert worker2.status_code == 200 and worker2.json()["notifications_sent"] == 0
        time.sleep(0.2)
        assert len(messages) == sent_count
    finally:
        server.shutdown()
        server.server_close()
