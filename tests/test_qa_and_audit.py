import calendar
import os
import sqlite3
import warnings
from datetime import datetime, timedelta
from pathlib import Path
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


def test_plain_language_answers_sources_unknown_arithmetic_and_workbook_exclusion(client):
    headers, _ = admin(client)
    today = datetime.now(ZoneInfo("Asia/Dubai")).date()
    owner = client.post("/owners", headers=headers, json={
        "name": "Al Noor Properties", "contact_email": "owner@alnoor.ae", "idempotency_key": "owner-1",
    }).json()
    building = client.post("/buildings", headers=headers, json={
        "owner_id": owner["id"], "name": "Al Noor Tower", "code": "BLD-01",
        "address": "Sheikh Zayed Road, Dubai", "idempotency_key": "bldg-1",
    }).json()
    wo = client.post("/work-orders", headers=headers, json={
        "building_id": building["id"], "work_order_no": "WO-1001", "title": "AC not cooling",
        "description": "Chiller alarm", "priority": "high", "reported_on": (today - timedelta(days=5)).isoformat(),
        "idempotency_key": "wo-1",
    }).json()
    contractor = client.post("/contractors", headers=headers, json={
        "name": "CoolFix Contracting LLC", "contact_email": "ops@coolfix.ae",
        "trade_licence_no": "DED-112233", "idempotency_key": "contractor-1",
    }).json()
    last_day = calendar.monthrange(today.year, today.month)[1]
    valid_to = today.replace(day=last_day).isoformat()
    valid_from = (today - timedelta(days=30)).isoformat()
    cover = client.post(f"/contractors/{contractor['id']}/covers", headers=headers,
        files={"file": ("policy.pdf", b"PDF sample policy", "application/pdf")},
        data={"kind": "Public Liability Insurance", "issuer": "Orient Insurance",
              "number": "POL-2025-001", "insured": "CoolFix Contracting LLC", "sum": "1000000",
              "currency": "AED", "valid_from": valid_from, "valid_to": valid_to,
              "idempotency_key": "cover-1"}).json()
    part = client.post("/parts", headers=headers, json={
        "code": "FILTER-01", "name": "AC Filter", "unit": "pcs", "idempotency_key": "part-1",
    }).json()
    store = client.post("/stores", headers=headers, json={
        "name": "Main Store", "code": "STORE-1", "idempotency_key": "store-1",
    }).json()
    client.post("/stock/levels", headers=headers, json={
        "part_id": part["id"], "store_id": store["id"], "on_hand": 1, "reorder_point": 5,
        "safety_stock": 2, "idempotency_key": "level-1",
    })
    budget_csv = b"building_code,cost_code,period,amount,currency\nBLD-01,ELEC,2025-01,1200.00,AED\n"
    cost_csv = b"building_code,cost_code,period,amount,currency\nBLD-01,ELEC,2025-01,1300.00,AED\n"
    common = {"building_column": "building_code", "cost_code_column": "cost_code",
              "period_column": "period", "amount_column": "amount", "currency_column": "currency"}
    assert client.post("/imports/budgets", headers=headers,
        files={"file": ("budget.csv", budget_csv, "text/csv")},
        data={**common, "source": "budget", "idempotency_key": "budget-1"}).status_code == 200
    assert client.post("/imports/costs", headers=headers,
        files={"file": ("costs.csv", cost_csv, "text/csv")},
        data={**common, "source": "costs", "idempotency_key": "cost-1"}).status_code == 200

    over = client.post("/qa/ask", headers=headers, json={"question": "Which buildings are over budget for period 2025-01?"})
    assert over.status_code == 200, over.text
    body = over.json()
    assert "BLD-01" in body["answer"] and body["sources"]
    assert any(s.get("period") == "2025-01" or "2025-01" in str(s) for s in body["sources"])
    assert body["model"] == "deterministic" and body["searched_by"]

    open_q = client.post("/qa/ask", headers=headers, json={
        "question": "how many work orders at Al Noor Tower are still open and for how long?",
    })
    assert open_q.status_code == 200, open_q.text
    assert "WO-1001" in open_q.json()["answer"] and open_q.json()["sources"]
    assert any(s.get("resource_id") == wo["id"] for s in open_q.json()["sources"])

    covers_q = client.post("/qa/ask", headers=headers, json={
        "question": "which contractor's insurance runs out this month?",
    })
    assert covers_q.status_code == 200, covers_q.text
    assert "CoolFix" in covers_q.json()["answer"] and covers_q.json()["sources"]
    assert any(s.get("resource_id") == cover["cover_id"] for s in covers_q.json()["sources"])

    stock_q = client.post("/qa/ask", headers=headers, json={"question": "Which spare parts are low in stock?"})
    assert stock_q.status_code == 200, stock_q.text
    assert "AC Filter" in stock_q.json()["answer"] and stock_q.json()["sources"]

    unknown = client.post("/qa/ask", headers=headers, json={"question": "Who won the football match yesterday?"})
    assert unknown.status_code == 200
    assert unknown.json()["answer"].startswith("I do not know")
    assert unknown.json()["sources"] == []

    vat = client.post("/qa/ask", headers=headers, json={"question": "What is the VAT on 1000?"})
    assert vat.status_code == 200, vat.text
    assert "50.00" in vat.json()["answer"] and "1050.00" in vat.json()["answer"]
    pct = client.post("/qa/ask", headers=headers, json={"question": "What is 15% of 200?"})
    assert pct.status_code == 200 and "30" in pct.json()["answer"]
    area = client.post("/qa/ask", headers=headers, json={"question": "What is the area of 4 by 5 metres?"})
    assert area.status_code == 200 and "20" in area.json()["answer"]

    secret_csv = (
        "building_code,cost_code,period,amount,currency,note\n"
        "BLD-01,ELEC,2025-02,10.00,AED,TOPSECRET-WORKBOOK-NOTE\n"
    ).encode()
    assert client.post("/imports/costs", headers=headers,
        files={"file": ("secret.csv", secret_csv, "text/csv")},
        data={**common, "source": "secret", "idempotency_key": "cost-secret-1"}).status_code == 200
    leak = client.post("/qa/ask", headers=headers, json={
        "question": "What is the TOPSECRET-WORKBOOK-NOTE in the uploaded workbook?",
    })
    assert leak.status_code == 200
    assert leak.json()["answer"].startswith("I do not know")
    assert "TOPSECRET-WORKBOOK-NOTE" not in leak.json()["answer"]
    assert all("file" not in str(s).lower() for s in leak.json()["sources"])


def test_audit_filters_and_tamper_detection(client):
    headers, login = admin(client)
    owner = client.post("/owners", headers=headers, json={
        "name": "Al Noor Properties", "contact_email": "owner@alnoor.ae", "idempotency_key": "owner-1",
    }).json()
    building = client.post("/buildings", headers=headers, json={
        "owner_id": owner["id"], "name": "Al Noor Tower", "code": "BLD-01",
        "address": "Dubai", "idempotency_key": "bldg-1",
    }).json()
    wo = client.post("/work-orders", headers=headers, json={
        "building_id": building["id"], "work_order_no": "WO-1001", "title": "AC not cooling",
        "description": "Chiller alarm", "priority": "high", "reported_on": "2025-01-10",
        "idempotency_key": "wo-1",
    }).json()
    filtered = client.get("/audit?resource_type=work_order&resource_id=" + wo["id"] + "&limit=50", headers=headers)
    assert filtered.status_code == 200, filtered.text
    body = filtered.json()
    assert body["count"] >= 1 and body["verified"] is True and body["violations"] == []
    assert all(e["resource_type"] == "work_order" and e["resource_id"] == wo["id"] for e in body["events"])
    assert any(e["action"] == "work_order.create" for e in body["events"])
    assert any("+04:00" in str(e["happened_at"]) for e in body["events"])
    bad = client.get("/audit?resource_type=not_a_type", headers=headers)
    assert bad.status_code == 422 and bad.json().get("field") == "resource_type"
    verify = client.get("/audit/verify", headers=headers)
    assert verify.status_code == 200, verify.text
    v = verify.json()
    assert v["verified"] is True and v["records_walked"] >= 1 and v["violations"] == []
    assert v["last"] and "hash" in v["last"]

    # Tamper directly in the store: the chain walk must find and name it.
    db_path = Path(os.environ["DATA_DIR"]) / "app.db"
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            "UPDATE audit_trail_entries SET details = ? WHERE tenant_id = ? AND number = (SELECT MAX(number) FROM audit_trail_entries WHERE tenant_id = ?)",
            ('{"tampered": true}', login["tenant_id"], login["tenant_id"]),
        )
        conn.commit()
    finally:
        conn.close()
    broken = client.get("/audit/verify", headers=headers)
    assert broken.status_code == 200, broken.text
    b = broken.json()
    assert b["verified"] is False and b["violations"]
    read_broken = client.get("/audit", headers=headers).json()
    assert read_broken["verified"] is False and read_broken["violations"]
