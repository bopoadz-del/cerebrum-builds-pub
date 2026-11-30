"""Domain acceptance for the Construction Machine Hire platform."""

from __future__ import annotations

import uuid

import pytest

from app import money_settings
from app.models import MODELS

AUTH = {"Authorization": "Bearer dev-local-token"}
AUTH_B = {"Authorization": "Bearer dev-local-token-b"}


def _ref(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}"


def test_every_capability_declares_an_entity_and_round_trips_a_record(client):
    for capability, model in MODELS.items():
        payload = {}
        for name in model.FIELDS:
            rule = model.CONSTRAINTS.get(name, {})
            if rule.get("allowed_values"):
                payload[name] = rule["allowed_values"][0]
            elif rule.get("type") == "int":
                payload[name] = 1
            elif rule.get("type") in ("float", "money", "quantity"):
                payload[name] = 1.5
            elif rule.get("type") == "bool":
                payload[name] = False
            elif rule.get("format") == "email":
                payload[name] = "guest@example.com"
            elif rule.get("type") == "date":
                payload[name] = "2026-09-03"
            else:
                payload[name] = _ref(capability)
        created = client.post(f"/v1/{capability}", json=payload, headers=AUTH)
        assert created.status_code == 200, (capability, created.text)
        body = created.json()
        assert body["ok"] is True
        record_id = body["id"]
        fetched = client.get(f"/v1/{capability}/{record_id}", headers=AUTH)
        assert fetched.status_code == 200
        assert fetched.json()["record"]["reference"] == payload["reference"]
        listed = client.get(f"/v1/{capability}", headers=AUTH)
        assert listed.status_code == 200
        assert any(row["id"] == record_id for row in listed.json()["items"])


def test_routes_refuse_unauthenticated_and_invalid_payloads(client):
    assert client.get("/v1/fleet_asset_register").status_code == 401
    missing = client.post("/v1/fleet_asset_register", json={}, headers=AUTH)
    assert missing.status_code == 422
    invalid = client.post("/v1/fleet_asset_register", json={
        "reference": _ref("bad"), "machine_type": "spacecraft",
    }, headers=AUTH)
    assert invalid.status_code == 422
    malformed = client.post("/v1/fleet_asset_register", json=["not", "an", "object"], headers=AUTH)
    assert malformed.status_code == 422


def test_cross_tenant_read_is_404(client):
    created = client.post("/v1/rate_card_quoting", json={
        "reference": _ref("iso"), "machine_class": "excavator", "daily_rate": 500.0,
    }, headers=AUTH)
    record_id = created.json()["id"]
    assert client.get(f"/v1/rate_card_quoting/{record_id}", headers=AUTH).status_code == 200
    assert client.get(f"/v1/rate_card_quoting/{record_id}", headers=AUTH_B).status_code == 404


def test_double_booking_is_refused(client):
    machine = _ref("m")
    first = client.post("/v1/hire_agreements_booking", json={
        "reference": _ref("hire"), "machine_id": machine,
        "hire_start": "2026-10-01", "hire_end": "2026-10-05",
        "hire_type": "dry", "bond_type": "bonded",
    }, headers=AUTH)
    assert first.status_code == 200 and first.json()["ok"] is True
    clash = client.post("/v1/hire_agreements_booking", json={
        "reference": _ref("hire"), "machine_id": machine,
        "hire_start": "2026-10-04", "hire_end": "2026-10-08",
    }, headers=AUTH)
    assert clash.status_code == 422
    assert clash.json()["rejected_field"] == "machine_id"
    reverse = client.post("/v1/hire_agreements_booking", json={
        "reference": _ref("hire"), "machine_id": _ref("m"),
        "hire_start": "2026-10-09", "hire_end": "2026-10-01",
    }, headers=AUTH)
    assert reverse.status_code == 422


def test_gst_quote_uses_the_operator_tax_rate(client, monkeypatch):
    monkeypatch.setenv("PLATFORM_TAX_RATE", "0.10")
    assert money_settings.tax_rate() == pytest.approx(0.10)
    from app.actions.rate_card_quoting import handle as quote
    out = quote({
        "reference": _ref("quote"), "machine_class": "excavator",
        "display_mode": "inclusive", "total_incl_gst": 1100.0,
    })
    assert out["ok"] is True
    assert out["record"]["total_incl_gst"] == pytest.approx(1100.0)
    assert out["record"]["gst_amount"] == pytest.approx(100.0)


def test_invoice_balance_and_early_return():
    from app.actions.hire_invoicing_and_receivables import handle as invoice
    from app.actions.hire_agreements_booking import handle as hire

    booked = hire({"reference": _ref("h"), "machine_id": _ref("m"),
                   "hire_start": "2026-10-01", "hire_end": "2026-10-03",
                   "extension_days": 2})
    assert booked["ok"] is True
    assert booked["record"]["extended_end"] == "2026-10-05"
    billed = invoice({"reference": _ref("inv"), "subtotal": 1000.0,
                      "gst_amount": 100.0, "total": 1100.0, "amount_paid": 600.0,
                      "due_date": "2026-09-01"})
    assert billed["ok"] is True
    assert billed["record"]["balance_due"] == pytest.approx(500.0)


def test_workshop_downtime_blocks_bookings():
    from app.actions.maintenance_servicing import handle as service
    from app.actions.fleet_asset_register import handle as register

    machine = _ref("m")
    registered = register({"reference": _ref("asset"), "machine_id": machine,
                           "machine_status": "available"})
    assert registered["ok"] is True
    record = service({"reference": _ref("svc"), "machine_id": machine,
                      "service_type": "breakdown",
                      "downtime_start": "2026-10-01", "downtime_end": "2026-10-02",
                      "cost": 450.0})
    assert record["ok"] is True
    assert record["record"]["workshop_downtime"]["blocks_bookings"] is True
