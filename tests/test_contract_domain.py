"""Customer-facing behaviour of the contracts-administration capabilities."""

from __future__ import annotations

import os

import pytest

from app.actions import (
    certificate_audit_history,
    client_reviewer_signoff_routing,
    contract_commercial_settings,
    delay_damages_accrual,
    payment_certificate_lifecycle,
    retention_auto_calculation,
    role_based_permissions,
)

AUTH = {"Authorization": "Bearer " + os.environ.get("PLATFORM_TOKEN", "dev-local-token")}


def test_certificate_captures_values_and_net_due():
    out = payment_certificate_lifecycle.handle({
        "reference": "ipc-1",
        "measured_value": 100000,
        "assessed_value": 90000,
        "previously_certified": 40000,
        "deductions": 5000,
        "retention_amount": 4500,
        "delay_damages_amount": 1500,
    })
    assert out["ok"] is True
    assert out["result"]["net_amount_due"] == 39000.0
    assert out["result"]["retention"]["amount"] == 4500.0


def test_certificate_lifecycle_refuses_unknown_stage():
    out = payment_certificate_lifecycle.handle({"certificate_status": "frozen"})
    assert out["ok"] is False
    assert out["rejected_field"] == "certificate_status"


def test_certificate_lifecycle_advances_through_stages():
    for stage, expected in [
        ("draft", "submitted"), ("submitted", "reviewed"),
        ("reviewed", "certified"), ("certified", "paid"),
    ]:
        out = payment_certificate_lifecycle.handle({"certificate_status": stage})
        assert out["result"]["next_status"] == expected
    assert payment_certificate_lifecycle.handle(
        {"certificate_status": "certified"}
    )["result"]["issued"] is True


def test_retention_is_calculated_from_configured_rate_not_assumed():
    configured = retention_auto_calculation.handle({
        "certified_amount": 100000,
        "retention_rate": 0.05,
        "retention_cap": 50000,
        "previously_retained": 1000,
    })
    assert configured["result"]["retention_amount"] == 5000.0
    assert configured["result"]["ledger_balance"] == 6000.0

    unset = retention_auto_calculation.handle({"certified_amount": 100000})
    assert unset["result"]["retention_configured"] is False
    assert unset["result"]["retention_amount"] == 0.0


def test_retention_cap_limits_the_deduction():
    out = retention_auto_calculation.handle({
        "certified_amount": 100000,
        "retention_rate": 0.10,
        "retention_cap": 4000,
        "previously_retained": 3000,
    })
    assert out["result"]["retention_amount"] == 1000.0
    assert out["result"]["ledger_balance"] == 4000.0


def test_retention_release_trigger_pays_out_of_the_ledger():
    out = retention_auto_calculation.handle({
        "certified_amount": 100000,
        "retention_rate": 0.05,
        "previously_retained": 0,
        "release_trigger": "practical_completion",
        "release_amount": 2000,
    })
    assert out["result"]["release_amount"] == 2000.0
    assert out["result"]["ledger_after_release"] == 3000.0


def test_delay_damages_accrue_day_by_day_after_completion():
    out = delay_damages_accrual.handle({
        "completion_date": "2026-01-01",
        "as_of_date": "2026-01-11",
        "delay_damages_rate": 1000,
        "rate_period": "day",
        "delay_damages_cap": 50000,
    })
    assert out["result"]["days_late"] == 10
    assert out["result"]["accrued_amount"] == 10000.0
    assert "10" in out["result"]["calculation_trail"]


def test_delay_damages_cap_stops_accrual():
    out = delay_damages_accrual.handle({
        "completion_date": "2026-01-01",
        "as_of_date": "2026-02-01",
        "delay_damages_rate": 1000,
        "rate_period": "day",
        "delay_damages_cap": 5000,
    })
    assert out["result"]["accrued_amount"] == 5000.0
    assert out["result"]["capped"] is True


def test_extension_of_time_changes_accrual_point():
    out = delay_damages_accrual.handle({
        "completion_date": "2026-01-01",
        "revised_completion_date": "2026-01-06",
        "as_of_date": "2026-01-11",
        "delay_damages_rate": 1000,
        "rate_period": "day",
    })
    assert out["result"]["effective_completion_date"] == "2026-01-06"
    assert out["result"]["days_late"] == 5


def test_delay_damages_before_completion_are_zero():
    out = delay_damages_accrual.handle({
        "completion_date": "2026-03-01",
        "as_of_date": "2026-01-01",
        "delay_damages_rate": 1000,
    })
    assert out["result"]["days_late"] == 0
    assert out["result"]["accrued_amount"] == 0.0


def test_weekly_rate_is_normalised_by_days_in_period():
    out = delay_damages_accrual.handle({
        "completion_date": "2026-01-01",
        "as_of_date": "2026-01-15",
        "delay_damages_rate": 7000,
        "rate_period": "week",
    })
    assert out["result"]["days_late"] == 14
    assert out["result"]["accrued_amount"] == 14000.0


def test_client_reviewer_routing_holds_certificate_until_decision():
    pending = client_reviewer_signoff_routing.handle({
        "certificate_reference": "ipc-1",
        "reviewer": "client@example.com",
    })
    assert pending["result"]["final"] is False
    assert pending["result"]["blocked_until_decision"] is True

    approved = client_reviewer_signoff_routing.handle({
        "certificate_reference": "ipc-1",
        "reviewer": "client@example.com",
        "decision": "approved",
    })
    assert approved["result"]["final"] is True


def test_client_reviewer_decision_requires_a_named_reviewer():
    out = client_reviewer_signoff_routing.handle({
        "certificate_reference": "ipc-1",
        "decision": "approved",
    })
    assert out["ok"] is False
    assert out["rejected_field"] == "reviewer"


def test_settings_expose_contract_figures_and_currency():
    out = contract_commercial_settings.handle({
        "contract_sum": 5000000,
        "retention_rate": 0.10,
        "retention_cap": 250000,
        "delay_damages_rate": 5000,
        "delay_damages_period": "day",
        "delay_damages_cap": 500000,
        "contractual_completion_date": "2026-06-30",
    })
    assert out["ok"] is True
    assert out["result"]["currency"] == "AED"
    assert out["result"]["contract_sum"] == 5000000.0
    assert out["result"]["contractual_completion_date"] == "2026-06-30"


def test_settings_refuse_unknown_delay_period():
    out = contract_commercial_settings.handle({"delay_damages_period": "month"})
    assert out["ok"] is False
    assert out["rejected_field"] == "delay_damages_period"


def test_client_reviewer_is_limited_to_signoff():
    reviewer = role_based_permissions.handle({
        "role": "client_reviewer", "permission": "review_signoff",
    })
    assert reviewer["result"]["allowed"] is True
    assert reviewer["result"]["external_role"] is True
    denied = role_based_permissions.handle({
        "role": "client_reviewer", "permission": "create_certificate",
    })
    assert denied["result"]["allowed"] is False


def test_finance_cannot_certify():
    out = role_based_permissions.handle({
        "role": "finance", "permission": "certify_certificate",
    })
    assert out["result"]["allowed"] is False


def test_unknown_role_is_refused():
    out = role_based_permissions.handle({"role": "administrator"})
    assert out["ok"] is False


def test_audit_history_records_who_changed_what():
    out = certificate_audit_history.handle({
        "certificate_reference": "ipc-1",
        "actor": "qs@example.com",
        "event": "certificate.assessed_value.changed",
        "changes": {"assessed_value": 90000},
    })
    assert out["ok"] is True
    assert out["result"]["audit_entry_id"]
    assert out["result"]["replayable"] is True


def test_capability_routes_persist_and_return_records(client):
    body = {
        "reference": "ipc-route-1",
        "certificate_status": "draft",
        "measured_value": 1000,
    }
    created = client.post("/v1/payment_certificate_lifecycle", json=body, headers=AUTH)
    assert created.status_code == 200
    assert created.json()["ok"] is True
    record_id = created.json()["id"]
    fetched = client.get("/v1/payment_certificate_lifecycle/%s" % record_id, headers=AUTH)
    assert fetched.status_code == 200
    assert fetched.json()["record"]["reference"] == "ipc-route-1"
    listed = client.get("/v1/payment_certificate_lifecycle", headers=AUTH).json()
    assert any(row["reference"] == "ipc-route-1" for row in listed["items"])
    missing = client.get("/v1/payment_certificate_lifecycle/999999", headers=AUTH)
    assert missing.status_code == 404


def test_routes_require_a_token(client):
    assert client.get("/v1/payment_certificate_lifecycle").status_code == 401
    assert client.post("/v1/payment_certificate_lifecycle", json={}).status_code == 401


def test_routes_refuse_a_non_object_body(client):
    resp = client.post("/v1/payment_certificate_lifecycle", json=[1, 2], headers=AUTH)
    assert resp.status_code == 422


def test_tenant_isolation_hides_other_tenants_record(client):
    saved = client.post(
        "/v1/payment_certificate_lifecycle",
        json={"reference": "platform-only"},
        headers=AUTH,
    ).json()
    other = {"Authorization": "Bearer " + os.environ["PLATFORM_TOKEN_B"]}
    assert client.get(
        "/v1/payment_certificate_lifecycle/%s" % saved["id"], headers=other
    ).status_code == 404


@pytest.mark.parametrize("capability_id", [
    "payment_certificate_lifecycle", "retention_auto_calculation",
    "delay_damages_accrual", "client_reviewer_signoff_routing",
    "contract_commercial_settings", "role_based_permissions",
    "certificate_audit_history", "code", "config", "review", "team",
    "workflow", "notification",
])
def test_every_capability_round_trips(client, capability_id):
    created = client.post("/v1/" + capability_id, json={"reference": "rt-1"}, headers=AUTH)
    assert created.status_code == 200, created.text
    assert created.json()["ok"] is True, created.text
    listed = client.get("/v1/" + capability_id, headers=AUTH).json()
    assert any(row["reference"] == "rt-1" for row in listed["items"])
