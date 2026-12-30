"""Test configuration: a fresh temporary DATA_DIR, generated secrets, the
documented defaults, generated setup codes and passwords and an in-process
test client; no server is started and no real code or secret is written in
these files."""

from __future__ import annotations

import secrets
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SETUP_CODE = secrets.token_urlsafe(18)
ADMIN_EMAIL = "platform.admin@example.com"
ADMIN_CODE = secrets.token_urlsafe(18)
ADMIN_PASSWORD = secrets.token_urlsafe(18)
MANAGER_PASSWORD = secrets.token_urlsafe(18)
STAFF_PASSWORD = secrets.token_urlsafe(18)
NEW_MANAGER_PASSWORD = secrets.token_urlsafe(18)
RESET_PASSWORD = secrets.token_urlsafe(18)
ANOTHER_PASSWORD = secrets.token_urlsafe(18)
WRONG_PASSWORD = secrets.token_urlsafe(18)


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def env(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv("AUTH_SECRET", secrets.token_urlsafe(32))
    monkeypatch.setenv("AUDIT_SECRET", secrets.token_urlsafe(32))
    monkeypatch.setenv("PLATFORM_COUNTRY", "AE")
    monkeypatch.setenv("PLATFORM_CURRENCY", "AED")
    monkeypatch.setenv("PLATFORM_TAX_RATE", "0.05")
    monkeypatch.setenv("SHOP_TIMEZONE", "Asia/Dubai")
    monkeypatch.setenv("PLATFORM_PUBLIC_URL", "http://localhost:8000")
    monkeypatch.setenv("SHOP_OPEN_SETUP_CODE", SETUP_CODE)
    monkeypatch.setenv("PLATFORM_ADMIN_EMAIL", ADMIN_EMAIL)
    monkeypatch.setenv("PLATFORM_ADMIN_SETUP_CODE", ADMIN_CODE)
    for name in (
        "EMAIL_PROVIDER", "SENDGRID_API_KEY", "SMTP_HOST", "SMTP_PORT",
        "SMTP_USER", "SMTP_PASS", "AWS_REGION", "DEFAULT_FROM_EMAIL", "DATABASE_URL",
    ):
        monkeypatch.delenv(name, raising=False)
    from app import accounts, audit_log, db, tenancy

    db.reset_connections()
    accounts.reset_cache()
    tenancy.reset_cache()
    audit_log.reset_cache()
    yield {"data_dir": data_dir}
    db.reset_connections()
    accounts.reset_cache()
    tenancy.reset_cache()
    audit_log.reset_cache()


@pytest.fixture()
def client(env):
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        yield c


def open_shop(client, shop_name="Desert Tools LLC", manager_name="Amina Manager",
              email="amina.manager@example.com", password=MANAGER_PASSWORD, setup_code=SETUP_CODE):
    r = client.post("/api/shops/open", json={
        "shop_name": shop_name, "manager_name": manager_name, "manager_email": email,
        "manager_password": password, "setup_code": setup_code,
    })
    assert r.status_code == 201, r.text
    body = r.json()
    s = client.post("/api/auth/sign-in", json={"email": email, "password": password})
    assert s.status_code == 200, s.text
    session = s.json()
    return {
        "shop_id": body["shop_id"], "user_id": body["manager_user_id"], "email": email,
        "token": session["access_token"], "headers": auth(session["access_token"]),
        "session": session,
    }


def add_staff(client, manager_headers, name="Omar Counter", email="omar.counter@example.com",
              role="counter", password=STAFF_PASSWORD):
    r = client.post("/api/staff", json={"name": name, "email": email, "role": role, "password": password}, headers=manager_headers)
    assert r.status_code == 201, r.text
    body = r.json()
    s = client.post("/api/auth/sign-in", json={"email": email, "password": password})
    assert s.status_code == 200, s.text
    return {"user_id": body["user_id"], "email": email, "role": role, "token": s.json()["access_token"], "headers": auth(s.json()["access_token"])}


def make_customer(client, headers, name="Sara Customer", phone="+971501234567",
                  email="sara.customer@example.com", with_photo=True, photo=b"sample-id-file"):
    files = {"id_photo": ("id.png", photo, "image/png")} if with_photo else None
    data = {"name": name, "phone": phone}
    if email is not None:
        data["email"] = email
    r = client.post("/api/customers", data=data, files=files, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


def make_tool(client, headers, number="T-114", daily_price="50.00", deposit="300.00", with_photo=True, photo=b"sample-tool-file"):
    files = {"photo": ("tool.png", photo, "image/png")} if with_photo else None
    r = client.post("/api/tools", data={"number": number, "daily_price": daily_price, "deposit": deposit}, files=files, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


def iso(day: date) -> str:
    return day.isoformat()


def today():
    from app import clock

    return clock.today()


def days(n: int) -> str:
    return iso(today() + timedelta(days=n))


def book_tool(client, headers, customer_id, tool_id, from_date=None, to_date=None):
    from_date = from_date or days(0)
    to_date = to_date or days(4)
    r = client.post("/api/bookings", json={"customer_id": customer_id, "tool_id": tool_id, "from_date": from_date, "to_date": to_date}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


def record_deposit(client, headers, booking_id, amount="300.00"):
    r = client.post(f"/api/bookings/{booking_id}/deposit", json={"amount": amount}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def hand_out(client, headers, booking_id, condition="Flawless, tested at counter", photo=b"sample-handout-photo"):
    r = client.post(
        f"/api/bookings/{booking_id}/hand-out",
        data={"condition_note": condition},
        files={"photo": ("handout.png", photo, "image/png")},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def returned_hire(client, headers, tool_number="T-114", daily_price="50.00", deposit="300.00",
                  customer_name="Sara Customer", with_photo=True, from_date=None, to_date=None,
                  condition="Scratched casing", return_date=None):
    customer = make_customer(client, headers, name=customer_name, with_photo=with_photo)
    tool = make_tool(client, headers, number=tool_number, daily_price=daily_price, deposit=deposit)
    booking = book_tool(client, headers, customer["customer_id"], tool["tool_id"], from_date=from_date, to_date=to_date)
    record_deposit(client, headers, booking["booking_id"], amount=deposit)
    hire = hand_out(client, headers, booking["booking_id"])
    r = client.post(f"/api/hires/{hire['hire_id']}/return", json={"return_date": return_date or days(0), "note": "Returned at counter"}, headers=headers)
    assert r.status_code == 200, r.text
    r = client.post(
        f"/api/hires/{hire['hire_id']}/condition",
        data={"condition_note": condition},
        files={"photo": ("return.png", b"sample-return-photo", "image/png")},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    return {"customer": customer, "tool": tool, "booking": booking, "hire": hire}
