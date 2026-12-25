import os
import warnings

import pytest
from fastapi.testclient import TestClient

warnings.filterwarnings("ignore")

SECRET = "T3st-S3cret-Key-0123456789-abcdefghijklmnop"


def configure(monkeypatch, data_dir, **extra):
    values = {
        "DATA_DIR": str(data_dir),
        "DATABASE_URL": "",
        "AUTH_SECRET": SECRET,
        "FIRST_ADMIN_EMAIL": "admin@example.ae",
        "FIRST_ADMIN_PASSWORD": "StrongPass123!",
        "FIRST_ADMIN_NAME": "Office Admin",
        "OFFICE_ALERT_EMAIL": "admin@example.ae",
        "PLATFORM_COUNTRY": "AE",
        "PLATFORM_CURRENCY": "AED",
        "PLATFORM_TAX_RATE": "0.05",
        "PLATFORM_TIME_ZONE": "Asia/Dubai",
        "STOCK_COVER_LOW_DAYS": "30",
        "STOCK_COUNT_DIFF_PERCENT": "10",
        "WORK_ORDER_SILENCE_DAYS": "3",
        "WORKER_INTERVAL_SECONDS": "3600",
        "EMAIL_PROVIDER": "",
        "SMTP_HOST": "",
        "SMTP_PORT": "",
        "SMTP_USER": "",
        "SMTP_PASS": "",
        "SMTP_URL": "",
        "SENDGRID_API_KEY": "",
        "AWS_REGION": "",
        "DEFAULT_FROM_EMAIL": "",
    }
    values.update(extra)
    for key, value in values.items():
        monkeypatch.setenv(key, value)


@pytest.fixture
def client(tmp_path, monkeypatch):
    configure(monkeypatch, tmp_path / "data")
    from app.adapters import database_adapter as db
    db.reset_caches()
    from app.main import app
    with TestClient(app) as test_client:
        yield test_client
    db.reset_caches()


def bootstrap_and_login(client):
    r = client.post("/users", json={
        "email": "admin@example.ae", "password": "StrongPass123!",
        "name": "Office Admin", "role": "office_manager",
        "idempotency_key": "bootstrap-admin-1",
    })
    assert r.status_code == 200, r.text
    r = client.post("/auth/login", json={"email": "admin@example.ae", "password": "StrongPass123!"})
    assert r.status_code == 200, r.text
    token = r.json()["access_token"]
    return {"Authorization": "Bearer " + token}, r.json()


def test_health_page_and_capabilities_are_open(client):
    health = client.get("/health")
    assert health.status_code == 200
    body = health.json()
    assert body["status"] == "healthy" and body["database"] is True
    page = client.get("/")
    assert page.status_code == 200
    assert "text/html" in page.headers.get("content-type", "")
    assert "<html" in page.text and "Building Maintenance Platform" in page.text
    assert "recorded" in page.text.lower() or "Recorded" in page.text
    caps = client.get("/v1/capabilities")
    assert caps.status_code == 200
    data = caps.json()
    assert data["capabilities"] and data["product"] and data["authority_label"]
    ids = {c["id"] for c in data["capabilities"]}
    assert "accounts_and_sign_in" in ids and "work_order_lifecycle" in ids
    # Open routes need no sign-in; another route refuses missing sign-in with 401.
    assert client.get("/owners").status_code == 401


def test_bootstrap_login_and_default_admin_named_by_settings(client):
    # While settings are present, a mismatching bootstrap is refused.
    wrong = client.post("/users", json={
        "email": "someone@example.ae", "password": "StrongPass123!",
        "name": "Office Admin", "role": "office_manager",
        "idempotency_key": "bootstrap-wrong",
    })
    assert wrong.status_code == 403
    headers, login = bootstrap_and_login(client)
    assert login["role"] == "office_manager" and login["tenant_id"] and login["user_id"]
    assert login["token_type"].lower() == "bearer" and login["expires_in"] > 0
    # The first administrator exists now: an unauthenticated bootstrap call is refused.
    again = client.post("/users", json={
        "email": "admin@example.ae", "password": "StrongPass123!",
        "name": "Office Admin", "role": "office_manager",
        "idempotency_key": "bootstrap-admin-2",
    })
    assert again.status_code == 401
    users = client.get("/users", headers=headers)
    assert users.status_code == 200
    assert any(u["email"] == "admin@example.ae" and u["role"] == "office_manager" for u in users.json()["users"])


def test_bootstrap_refuses_when_first_admin_settings_are_unset(tmp_path, monkeypatch):
    configure(monkeypatch, tmp_path / "unset", FIRST_ADMIN_EMAIL="", FIRST_ADMIN_PASSWORD="", FIRST_ADMIN_NAME="")
    from app.adapters import database_adapter as db
    db.reset_caches()
    from app.main import app
    with TestClient(app) as c:
        r = c.post("/users", json={
            "email": "admin@example.ae", "password": "StrongPass123!",
            "name": "Office Admin", "role": "office_manager",
            "idempotency_key": "bootstrap-unset",
        })
        assert r.status_code == 503
        assert "FIRST_ADMIN_EMAIL" in (r.json().get("message") or r.text)
    db.reset_caches()


def test_health_is_unhealthy_when_store_cannot_be_reached(tmp_path, monkeypatch):
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory", encoding="utf-8")
    unreachable = blocker / "app.db"
    configure(monkeypatch, tmp_path / "data2", DATABASE_URL=str(unreachable))
    from app.adapters import database_adapter as db
    db.reset_caches()
    from app.main import app
    with TestClient(app) as c:
        r = c.get("/health")
        assert r.status_code == 503
        assert r.json()["status"] == "unhealthy" and r.json()["database"] is False
    db.reset_caches()
