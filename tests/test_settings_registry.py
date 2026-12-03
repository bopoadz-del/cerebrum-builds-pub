"""Commercial settings registry and grounded commercial ledgers.

These tests exercise the capability as a function of its published schema
(not a hand-picked payload) and assert that the figures a certificate
settles into the ledgers are computed from the contract's configured terms.
"""

from __future__ import annotations

import uuid

import pytest

from app.models import fields_for

AUTH = {"Authorization": "Bearer " + __import__("os").environ.get("PLATFORM_TOKEN", "dev-local-token")}


def _ref(prefix: str) -> str:
    return prefix + "-" + uuid.uuid4().hex[:8]


def _schema_value(field):
    """A value the published field contract accepts, from the contract alone."""
    allowed = field.get("allowed_values")
    if allowed:
        return allowed[0]
    kind = field.get("type")
    if kind == "bool":
        return False
    if kind in ("int", "float"):
        return field.get("min", 1)
    return "sample"


def _schema_payload(overrides=None):
    payload = {}
    for field in fields_for("commercial_settings_control"):
        payload[field["name"]] = _schema_value(field)
    payload.update(overrides or {})
    return payload


def test_every_schema_built_settings_payload_is_stored(client):
    first = _schema_payload({"contract_reference": _ref("schema")})
    second = _schema_payload(
        {
            "contract_reference": _ref("schema"),
            "retention_percentage": 0.04,
            "delay_damages_rate": 7.5,
            "retention_release_trigger": "half_release",
        }
    )
    answers = []
    for payload in (first, second):
        response = client.post("/v1/commercial_settings_control", json=payload, headers=AUTH)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["ok"] is True
        assert body["id"] == body["record"]["id"]
        answers.append(body)
    assert answers[0]["id"] != answers[1]["id"]


def test_settings_record_moves_with_the_configured_figures(client):
    contract = _ref("moves")
    first = client.post(
        "/v1/commercial_settings_control",
        json={
            "contract_reference": contract,
            "retention_percentage": 0.03,
            "retention_cap": 150.0,
            "retention_release_trigger": "on_issue",
            "delay_damages_rate": 9.0,
            "delay_damages_cap": 300.0,
            "delay_damages_grace_days": 2,
            "vat_enabled": True,
            "vat_rate": 0.05,
            "actor_role": "contracts_manager",
        },
        headers=AUTH,
    ).json()["record"]
    second = client.post(
        "/v1/commercial_settings_control",
        json={
            "contract_reference": contract,
            "retention_percentage": 0.08,
            "retention_cap": 400.0,
            "retention_release_trigger": "half_release",
            "retention_half_release_fraction": 0.5,
            "delay_damages_rate": 14.0,
            "delay_damages_cap": 900.0,
            "delay_damages_grace_days": 5,
            "vat_enabled": False,
            "vat_rate": 0.0,
            "actor_role": "quantity_surveyor",
        },
        headers=AUTH,
    ).json()["record"]
    assert (first["retention_percentage"], second["retention_percentage"]) == (0.03, 0.08)
    assert (first["delay_damages_rate"], second["delay_damages_rate"]) == (9.0, 14.0)
    assert first["retention_release_trigger"] != second["retention_release_trigger"]
    assert first["settings_fingerprint"] != second["settings_fingerprint"]
    assert second["retention_release_share"] == 0.5
    assert second["actor_role"] == "quantity_surveyor"


def test_settings_post_contract_is_a_write_not_an_action_enum():
    published = {field["name"]: field for field in fields_for("commercial_settings_control")}
    assert "settings_action" not in published
    assert "contract_reference" in published


def _issue_certificate(client, contract, number, measured, valuation):
    base = {
        "certificate_number": number,
        "contract_reference": contract,
        "measured_amount": measured,
        "valuation_date": valuation,
        "completion_date": "2026-09-01",
    }
    for action in ("raise", "review", "approve", "issue"):
        response = client.post(
            "/v1/interim_payment_certificates",
            json={**base, "certificate_action": action},
            headers=AUTH,
        )
        assert response.status_code == 200, response.text
        assert response.json()["ok"] is True
    return response.json()["record"]


def test_issue_stamps_grounded_retention_and_delay_ledger_rows(client):
    contract = _ref("ground")
    client.post(
        "/v1/commercial_settings_control",
        json={
            "contract_reference": contract,
            "retention_percentage": 0.05,
            "retention_cap": 30.0,
            "delay_damages_rate": 10.0,
            "delay_damages_cap": 25.0,
            "delay_damages_grace_days": 0,
        },
        headers=AUTH,
    )
    _issue_certificate(client, contract, _ref("ipc"), 1000.0, "2026-09-06")
    retention = [
        row
        for row in client.get("/v1/retention_ledger", headers=AUTH).json()["items"]
        if row["contract_reference"] == contract
    ][0]
    delay = [
        row
        for row in client.get("/v1/delay_damages_deduction", headers=AUTH).json()["items"]
        if row["contract_reference"] == contract
    ][0]
    assert retention["retention_withheld"] == 30.0
    assert retention["cap_applied"] is True
    assert delay["days_late"] == 5
    assert delay["damages_due"] == 50.0
    assert delay["deduction_amount"] == 25.0
    assert delay["cap_remaining"] == 25.0
    assert delay["cap_remaining_after"] == 0.0
    assert delay["cap_reached"] is True
    assert delay["traced_completion_date"] == "2026-09-01"


def test_second_certificate_ledger_carries_previously_deducted(client):
    contract = _ref("prior")
    client.post(
        "/v1/commercial_settings_control",
        json={
            "contract_reference": contract,
            "retention_percentage": 0.05,
            "retention_cap": 0.0,
            "delay_damages_rate": 10.0,
            "delay_damages_cap": 0.0,
            "delay_damages_grace_days": 0,
        },
        headers=AUTH,
    )
    _issue_certificate(client, contract, _ref("ipc"), 1000.0, "2026-09-04")
    certificate = _issue_certificate(client, contract, _ref("ipc"), 500.0, "2026-09-08")
    rows = [
        row
        for row in client.get("/v1/delay_damages_deduction", headers=AUTH).json()["items"]
        if row["contract_reference"] == contract
    ]
    assert len(rows) == 2
    latest = max(rows, key=lambda row: row["id"])
    assert latest["previously_deducted"] == rows[0]["deduction_amount"]
    assert latest["damages_due"] == 70.0
    assert latest["deduction_amount"] == certificate["delay_damages_amount"]


def test_billing_reports_platform_currency_and_measured_certificates(client):
    from app import money_settings

    contract = _ref("bill")
    certificate = _issue_certificate(client, contract, _ref("ipc"), 800.0, "2026-09-03")
    response = client.post(
        "/v1/billing",
        json={
            "certificate_reference": certificate["certificate_number"],
            "customer_reference": contract,
            "billing_action": "record_usage",
        },
        headers=AUTH,
    )
    assert response.status_code == 200, response.text
    record = response.json()["record"]
    assert record["currency"] == money_settings.currency()
    assert record["certificates_billed"] == 1
    assert record["amount"] == certificate["net_amount"]


def test_client_response_is_recorded_on_the_certificate(client):
    contract = _ref("reply")
    certificate = _issue_certificate(client, contract, _ref("ipc"), 400.0, "2026-09-03")
    number = certificate["certificate_number"]
    response = client.post(
        "/v1/client_reviewer_signoff",
        json={
            "certificate_reference": number,
            "client_reviewer": "reviewer@client.ae",
            "signoff_action": "record_response",
            "signoff_decision": "accepted_with_comments",
            "response_note": "release retention after defects close",
        },
        headers=AUTH,
    )
    assert response.status_code == 200, response.text
    stored = [
        row
        for row in client.get("/v1/interim_payment_certificates", headers=AUTH).json()["items"]
        if row["certificate_number"] == number
    ]
    latest = max(stored, key=lambda row: row["id"])
    assert latest["client_response"] == "accepted_with_comments"
    assert latest["signoff_status"] == "client_responded"
    assert latest["client_reviewer"] == "reviewer@client.ae"
