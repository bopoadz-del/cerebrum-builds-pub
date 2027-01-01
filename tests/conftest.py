"""Shared setup for the tests: a fresh data folder and the deploy settings each test needs."""

from __future__ import annotations

import os

os.environ.setdefault("AUTH_SECRET", "test-only-secret-that-is-long-enough-0123456789")
os.environ.setdefault("INSTALL_ADMIN_EMAIL", "owner@example.com")
os.environ.setdefault("INSTALL_ADMIN_SETUP_CODE", "SETUP-CODE-FOR-TESTS-9Q4W")
os.environ.setdefault("PLATFORM_TIMEZONE", "Australia/Sydney")

import pytest

OWNER = {"shop_name": "Harbour Hire", "admin_name": "Alex Owner", "email": "owner@example.com",
         "password": "HireDesk-Owner-2027!", "setup_code": "SETUP-CODE-FOR-TESTS-9Q4W"}


@pytest.fixture()
def client(tmp_path):
    """A test client on a store of its own, with everything the product caches let go."""
    os.environ["DATA_DIR"] = str(tmp_path)
    os.environ["PLATFORM_TIMEZONE"] = "Australia/Sydney"
    os.environ.pop("PLATFORM_COUNTRY", None)
    os.environ.pop("PLATFORM_CURRENCY", None)
    os.environ.pop("PLATFORM_TAX_RATE", None)
    os.environ.pop("SMTP_URL", None)
    os.environ["INSTALL_ADMIN_EMAIL"] = "owner@example.com"
    os.environ["INSTALL_ADMIN_SETUP_CODE"] = "SETUP-CODE-FOR-TESTS-9Q4W"
    from app import audit, auth, rbac, store
    store.reset()
    auth.reset()
    audit.reset()
    rbac.reset()
    from fastapi.testclient import TestClient
    import app.main as main
    return TestClient(main.app)


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def bootstrap(client):
    r = client.post("/api/install/bootstrap", json=OWNER)
    assert r.status_code == 200, r.text
    return r.json()


def login(client, email: str, password: str):
    r = client.post("/api/auth/login", json={"email": email, "password": password, "device": "pytest"})
    assert r.status_code == 200, r.text
    return r.json()


def signed_in(client):
    """The first manager, signed in: (token, shop_id, user_id)."""
    boot = bootstrap(client)
    pair = login(client, OWNER["email"], OWNER["password"])
    return pair["access_token"], boot["shop_id"], boot["user_id"]


def add_staff(client, token: str, name: str, email: str, password: str, role: str) -> dict:
    r = client.post("/api/staff", json={"name": name, "email": email, "password": password, "role": role},
                    headers=bearer(token))
    assert r.status_code == 200, r.text
    return r.json()


def staff_token(client, manager_token: str, name: str, email: str, password: str, role: str) -> tuple[str, str]:
    made = add_staff(client, manager_token, name, email, password, role)
    pair = login(client, email, password)
    return pair["access_token"], made["user_id"]


def add_customer(client, token: str, name: str = "Jamie Customer", phone: str = "0400111222",
                 email: str | None = "jamie@example.com", content: bytes = b"sample-id-photo-bytes") -> dict:
    data = {"name": name, "phone": phone}
    if email:
        data["email"] = email
    r = client.post("/api/customers", data=data,
                    files={"id_photo": ("id.png", content, "image/png")}, headers=bearer(token))
    assert r.status_code == 200, r.text
    return r.json()


def add_tool(client, token: str, number: str = "HD-001", daily_price: str = "45.00", deposit: str = "100.00") -> dict:
    r = client.post("/api/tools", json={"number": number, "daily_price": daily_price, "deposit": deposit},
                    headers=bearer(token))
    assert r.status_code == 200, r.text
    return r.json()


def add_booking(client, token: str, tool_id: str, customer_id: str, from_date: str, to_date: str) -> dict:
    r = client.post("/api/bookings", json={"tool_id": tool_id, "customer_id": customer_id,
                                           "from_date": from_date, "to_date": to_date}, headers=bearer(token))
    assert r.status_code == 200, r.text
    return r.json()


def day(offset: int) -> str:
    from datetime import timedelta
    from app import clock
    return (clock.today() + timedelta(days=offset)).isoformat()


def booked_hire(client, token: str, *, number: str = "HD-001", price: str = "45.00", deposit: str = "100.00",
                from_offset: int = 0, to_offset: int = 1):
    """A customer, a tool, a booking and its deposit taken: what hand out needs."""
    customer = add_customer(client, token, name=f"Customer of {number}", email=f"{number.lower()}@example.com")
    tool = add_tool(client, token, number=number, daily_price=price, deposit=deposit)
    booking = add_booking(client, token, tool["tool_id"], customer["customer_id"], day(from_offset), day(to_offset))
    taken = client.post(f"/api/bookings/{booking['booking_id']}/deposit", json={"amount": deposit}, headers=bearer(token))
    assert taken.status_code == 200, taken.text
    return customer, tool, booking


def hand_out(client, token: str, booking_id: str, condition: str = "Clean, no visible damage"):
    r = client.post(f"/api/bookings/{booking_id}/hand-out", data={"condition": condition},
                    files={"photo": ("handout.png", b"\x89PNG\r\n\x1a\nhandout", "image/png")}, headers=bearer(token))
    assert r.status_code == 200, r.text
    return r.json()


def return_tool(client, token: str, booking_id: str, returned_on: str, condition: str = "Returned with scratches"):
    r = client.post(f"/api/bookings/{booking_id}/return",
                    data={"returned_on": returned_on, "condition": condition},
                    files={"photo": ("return.png", b"\x89PNG\r\n\x1a\nreturn", "image/png")}, headers=bearer(token))
    assert r.status_code == 200, r.text
    return r.json()
