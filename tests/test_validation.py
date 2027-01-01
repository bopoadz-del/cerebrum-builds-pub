"""Bad input is refused, never stored, and never ends in a server error."""

from __future__ import annotations

import os

from conftest import add_tool, bearer, signed_in

GARBAGE = [None, "", "x" * 5000, "日本語のテキスト" * 20, 10 ** 40, -1, "9999-12-31",
           "an-id-nobody-made", {"nested": "object"}, ["list"], True]


def test_missing_required_fields_are_refused_naming_the_field(client):
    token, shop_id, owner_id = signed_in(client)
    cases = [
        ("/api/tools", {"daily_price": "45.00", "deposit": "100.00"}, "number"),
        ("/api/tools", {"number": "HD-001", "deposit": "100.00"}, "daily_price"),
        ("/api/bookings", {"tool_id": "t", "from_date": "2027-01-01", "to_date": "2027-01-02"}, "customer_id"),
        ("/api/auth/login", {"email": "owner@example.com"}, "password"),
        ("/api/chat", {}, "question"),
        ("/api/notifications/send", {"kind": "test_message"}, "staff_id"),
    ]
    for path, body, field in cases:
        got = client.post(path, json=body, headers=bearer(token))
        assert got.status_code == 422, (path, got.status_code, got.text)
        assert got.json().get("field") == field, (path, got.json())
        assert field in got.json()["detail"]


def test_a_field_with_a_fixed_set_refuses_another_value(client):
    token, shop_id, owner_id = signed_in(client)
    staff = client.post("/api/staff", json={"name": "Casey Counter", "email": "casey@example.com",
                                            "password": "Casey-Counter-2027!", "role": "counter"}, headers=bearer(token)).json()
    bad_role = client.post(f"/api/staff/{staff['user_id']}/role", json={"role": "owner"}, headers=bearer(token))
    assert bad_role.status_code == 422 and bad_role.json().get("field") == "role"
    bad_kind = client.post("/api/notifications/send", json={"staff_id": staff["user_id"], "kind": "junk"},
                           headers=bearer(token))
    assert bad_kind.status_code == 422 and bad_kind.json().get("field") == "kind"


def test_bad_amounts_and_dates_are_refused(client):
    token, shop_id, owner_id = signed_in(client)
    for bad in ["abc", "-5.00", "1e999", "12.345", 10 ** 40, "", None, True]:
        got = client.post("/api/tools", json={"number": "HD-001", "daily_price": bad, "deposit": "100.00"},
                          headers=bearer(token))
        assert got.status_code == 422, (bad, got.status_code, got.text)
        assert got.json().get("field") == "daily_price"
    tool = add_tool(client, token, number="HD-002")
    for bad_date in ["2027-13-40", "not-a-date", "9999-12-31x", 10 ** 30]:
        got = client.get("/api/tools/free", params={"from_date": bad_date, "to_date": "2027-01-05"}, headers=bearer(token))
        assert got.status_code == 422, (bad_date, got.status_code, got.text)
        assert got.json().get("field") == "from_date"


def test_garbage_sent_to_every_route_never_ends_in_a_server_error(client):
    token, shop_id, owner_id = signed_in(client)
    tool = add_tool(client, token, number="HD-001")
    headers = bearer(token)
    posts = [
        "/api/install/bootstrap", "/api/auth/login", "/api/auth/refresh", "/api/auth/logout", "/api/auth/logout-all",
        "/api/auth/change-password", "/api/auth/forgot", "/api/auth/reset", "/api/shops", "/api/shops/select",
        "/api/staff", f"/api/staff/unknown-id/role", f"/api/staff/unknown-id/close", "/api/customers",
        "/api/customers/unknown-id/id-photo", "/api/tools", f"/api/tools/{tool['tool_id']}/repairs",
        "/api/repairs/unknown-id/close", "/api/bookings", "/api/bookings/unknown-id/deposit",
        "/api/bookings/unknown-id/hand-out", "/api/bookings/unknown-id/cancel", "/api/bookings/unknown-id/amend",
        "/api/bookings/unknown-id/return", "/api/bookings/unknown-id/late-fee/waive",
        "/api/bookings/unknown-id/damage-charges", "/api/damage-charges/unknown-id/approve",
        "/api/damage-charges/unknown-id/reject", "/api/damage-charges/unknown-id/withdraw",
        "/api/damage-charges/unknown-id/revise", "/api/damage-charges/unknown-id/correct-cost",
        "/api/bookings/unknown-id/settle", "/api/bookings/unknown-id/shortfall",
        "/api/bookings/unknown-id/documents", "/api/bookings/unknown-id/corrections", "/api/notifications/send",
        "/api/chat",
    ]
    for path in posts:
        for junk in GARBAGE:
            body = {"field": junk, "number": junk, "daily_price": junk, "deposit": junk, "name": junk,
                    "phone": junk, "email": junk, "password": junk, "setup_code": junk, "shop_name": junk,
                    "admin_name": junk, "role": junk, "tool_id": junk, "customer_id": junk, "from_date": junk,
                    "to_date": junk, "amount": junk, "condition": junk, "returned_on": junk, "reason": junk,
                    "description": junk, "cost": junk, "approved_cost": junk, "field_name": junk, "old_value": junk,
                    "new_value": junk, "old_cost": junk, "new_cost": junk, "document_type": junk, "action": junk,
                    "staff_id": junk, "kind": junk, "question": junk, "old_password": junk, "new_password": junk,
                    "token": junk, "outcome": junk, "started_on": junk, "closed_on": junk, "within_month": junk,
                    "shop_id": junk}
            if junk is None:
                body = {}
            else:
                body = {k: (junk if not isinstance(junk, (dict, list)) else junk) for k in body}
            got = client.post(path, json=body, headers=headers)
            assert got.status_code < 500, (path, junk, got.status_code, got.text[:200])
    patches = [f"/api/customers/unknown-id", f"/api/tools/{tool['tool_id']}", "/api/bookings/unknown-id/condition"]
    for path in patches:
        for junk in GARBAGE:
            got = client.patch(path, json={"name": junk, "phone": junk, "email": junk, "reason": junk,
                                           "number": junk, "daily_price": junk, "deposit": junk,
                                           "stage": junk, "condition": junk}, headers=headers)
            assert got.status_code < 500, (path, junk, got.status_code, got.text[:200])
    gets = ["/api/me", "/api/shops", "/api/customers", "/api/customers/unknown-id", "/api/tools",
            f"/api/tools/{tool['tool_id']}", f"/api/tools/{tool['tool_id']}/repairs", "/api/tools/free",
            "/api/bookings", "/api/bookings/unknown-id", "/api/bookings/unknown-id/corrections",
            "/api/bookings/unknown-id/damage-charges", "/api/files/unknown-id", "/api/documents/unknown-id",
            "/api/operations/today", "/api/reports/monthly", "/api/audit", "/api/audit/verify", "/api/notifications"]
    for path in gets:
        for junk in GARBAGE[:6]:
            got = client.get(path, params={"from_date": junk, "to_date": junk, "within_month": junk}, headers=headers)
            assert got.status_code < 500, (path, junk, got.status_code, got.text[:200])
    for path in [f"/api/customers/unknown-id", f"/api/tools/{tool['tool_id']}"]:
        got = client.delete(path, headers=headers)
        assert got.status_code < 500


def test_an_explicitly_empty_or_malformed_money_setting_is_refused_naming_it(client):
    token, shop_id, owner_id = signed_in(client)
    from conftest import add_customer
    customer = add_customer(client, token)
    from conftest import add_booking
    tool = add_tool(client, token, number="HD-001")
    booking = add_booking(client, token, tool["tool_id"], customer["customer_id"], "2027-01-02", "2027-01-03")
    client.post(f"/api/bookings/{booking['booking_id']}/deposit", json={"amount": "100.00"}, headers=bearer(token))
    os.environ["PLATFORM_TAX_RATE"] = ""
    try:
        from app import money
        from app.errors import SettingMissing
        try:
            money.tax_rate()
            raise AssertionError("an empty tax rate must be refused")
        except SettingMissing as exc:
            assert "PLATFORM_TAX_RATE" in str(exc)
        os.environ["PLATFORM_TAX_RATE"] = "not-a-number"
        try:
            money.tax_rate()
            raise AssertionError("a malformed tax rate must be refused")
        except SettingMissing as exc:
            assert "PLATFORM_TAX_RATE" in str(exc)
        got = client.post(f"/api/bookings/{booking['booking_id']}/hand-out", data={"condition": "Clean"},
                          files={"photo": ("h.png", b"\x89PNG\r\n\x1a\nh", "image/png")}, headers=bearer(token))
        assert got.status_code == 503 and "PLATFORM_TAX_RATE" in got.json()["detail"]
    finally:
        os.environ.pop("PLATFORM_TAX_RATE", None)
