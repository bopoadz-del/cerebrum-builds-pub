"""Domain tests: one per brief requirement, each constructing its own input."""

from __future__ import annotations

import os
import uuid

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)
AUTH = {"Authorization": "Bearer " + os.environ.get("PLATFORM_TOKEN", "dev-local-token")}


def _ref() -> str:
    return "contract-" + uuid.uuid4().hex[:8]


def _post(capability, payload):
    return client.post("/v1/" + capability, json=payload, headers=AUTH)


def _rows(capability):
    response = client.get("/v1/" + capability, headers=AUTH)
    assert response.status_code == 200, response.text
    return response.json()["items"]


def test_route_refuses_unauthenticated():
    assert client.get("/v1/audit").status_code == 401


def test_missing_required_field_is_422_naming_it():
    response = _post("interim_payment_certificates", {"contract_reference": "c"})
    assert response.status_code == 422
    assert response.headers.get("X-Rejected-Field") == '"certificate_number"'


def test_enum_vocabulary_is_422():
    response = _post(
        "interim_payment_certificates",
        {"certificate_number": "c1", "contract_reference": "c", "certificate_action": "teleport"},
    )
    assert response.status_code == 422
    assert response.headers.get("X-Rejection-Reason") == "not_allowed"


def test_interim_certificate_raise_and_status_trail():
    reference = _ref()
    response = _post(
        "interim_payment_certificates",
        {
            "certificate_number": "ipc-1-" + reference,
            "contract_reference": reference,
            "measured_amount": 500.0,
            "valuation_date": "2026-09-03",
            "completion_date": "2026-09-03",
            "certificate_action": "raise",
        },
    )
    assert response.status_code == 200
    record = response.json()["record"]
    assert record["status"] == "submitted"
    entries = record["status_trail"]
    assert any(entry.get("status") == "submitted" for entry in entries)


def test_certificate_review_approve_issue_chain():
    reference = _ref()
    base = {
        "certificate_number": "ipc-2-" + reference,
        "contract_reference": reference,
        "measured_amount": 100.0,
        "valuation_date": "2026-09-03",
        "completion_date": "2026-09-03",
    }
    for action, expected in (
        ("raise", "submitted"),
        ("review", "reviewed"),
        ("approve", "approved"),
        ("issue", "issued"),
    ):
        response = _post(
            "interim_payment_certificates",
            {**base, "certificate_action": action},
        )
        assert response.status_code == 200
        assert response.json()["record"]["status"] == expected
    assert response.json()["record"]["signoff_status"] == "routed_to_client_reviewer"


def test_commercial_settings_control_every_figure_is_a_setting():
    reference = _ref()
    response = _post(
        "commercial_settings_control",
        {
            "contract_reference": reference,
            "retention_percentage": 0.1,
            "retention_cap": 100.0,
            "retention_release_trigger": "half_release",
            "retention_half_release_fraction": 0.5,
            "delay_damages_rate": 10.0,
            "delay_damages_cap": 25.0,
            "delay_damages_grace_days": 0,
            "vat_enabled": True,
            "vat_rate": 0.05,
            "settings_action": "set",
        },
    )
    assert response.status_code == 200
    record = response.json()["record"]
    assert record["retention_percentage"] == 0.1
    assert record["delay_damages_rate"] == 10.0
    assert record["settings_action"] == "set"


def test_retention_is_calculated_from_settings_and_capped():
    reference = _ref()
    _post(
        "commercial_settings_control",
        {
            "contract_reference": reference,
            "retention_percentage": 0.1,
            "retention_cap": 100.0,
            "retention_release_trigger": "on_issue",
            "delay_damages_rate": 0.0,
            "delay_damages_cap": 0.0,
        },
    )
    response = _post(
        "interim_payment_certificates",
        {
            "certificate_number": "ipc-ret-" + reference,
            "contract_reference": reference,
            "measured_amount": 2000.0,
            "valuation_date": "2026-09-03",
            "certificate_action": "raise",
        },
    )
    assert response.status_code == 200
    assert response.json()["record"]["retention_amount"] == 100.0


def test_retention_ledger_carries_a_running_balance():
    reference = _ref()
    first = _post(
        "retention_ledger",
        {
            "contract_reference": reference,
            "certificate_reference": "ipc-a",
            "certified_amount": 1000.0,
            "retention_percentage": 0.1,
            "retention_cap": 0.0,
        },
    )
    assert first.status_code == 200
    assert first.json()["record"]["retention_withheld"] == 100.0
    second = _post(
        "retention_ledger",
        {
            "contract_reference": reference,
            "certificate_reference": "ipc-b",
            "certified_amount": 500.0,
            "retention_percentage": 0.1,
            "retention_cap": 0.0,
        },
    )
    assert second.status_code == 200
    assert second.json()["record"]["retention_balance"] == 150.0


def test_delay_damages_are_deducted_up_to_the_cap_and_traced():
    reference = _ref()
    response = _post(
        "delay_damages_deduction",
        {
            "contract_reference": reference,
            "completion_date": "2026-09-01",
            "period_end_date": "2026-09-05",
            "delay_damages_rate": 10.0,
            "delay_damages_cap": 25.0,
            "previously_deducted": 0.0,
        },
    )
    assert response.status_code == 200
    record = response.json()["record"]
    assert record["days_late"] == 4
    assert record["deduction_amount"] == 25.0
    assert record["cap_reached"] is True
    assert record["traced_completion_date"] == "2026-09-01"


def test_client_reviewer_signoff_is_routed_and_recorded():
    reference = _ref()
    response = _post(
        "client_reviewer_signoff",
        {
            "certificate_reference": "ipc-" + reference,
            "client_reviewer": "client-rep",
            "signoff_action": "route",
            "signoff_decision": "pending",
        },
    )
    assert response.status_code == 200
    assert response.json()["record"]["routed_at"]
    response = _post(
        "client_reviewer_signoff",
        {
            "certificate_reference": "ipc-" + reference,
            "client_reviewer": "client-rep",
            "signoff_action": "record_response",
            "signoff_decision": "accepted",
            "response_note": "accepted subject to retention release",
        },
    )
    assert response.status_code == 200
    record = response.json()["record"]
    assert record["signoff_decision"] == "accepted"
    assert record["responded_at"]


def test_role_based_permissions_gate_the_five_roles():
    engineer = _post(
        "role_based_permissions",
        {
            "member_name": "site-1",
            "member_role": "site_engineer",
            "requested_permission": "approve",
            "permission_action": "check",
        },
    )
    assert engineer.status_code == 200
    assert engineer.json()["record"]["allowed"] is False
    manager = _post(
        "role_based_permissions",
        {
            "member_name": "cm-1",
            "member_role": "contracts_manager",
            "requested_permission": "approve",
            "permission_action": "check",
        },
    )
    assert manager.status_code == 200
    assert manager.json()["record"]["allowed"] is True


def test_contract_document_grounding_is_content_addressed():
    text = "12.2 Retention shall be released on the half-release trigger.\n13.1 Delay damages accrue daily."
    response = _post(
        "contract_document_grounding",
        {
            "document_type": "conditions_of_contract",
            "filename": "conditions.txt",
            "source_text": text,
            "grounding_action": "ingest",
        },
    )
    assert response.status_code == 200
    record = response.json()["record"]
    assert len(record["content_hash"]) == 64
    assert record["document_id"] == record["content_hash"]
    assert any(clause.get("clause_reference") == "12.2" for clause in record["extracted_clauses"])


def test_certificates_are_viewable_and_exported_inside_the_platform():
    reference = _ref()
    _post(
        "interim_payment_certificates",
        {
            "certificate_number": "ipc-exp-" + reference,
            "contract_reference": reference,
            "measured_amount": 750.0,
            "valuation_date": "2026-09-03",
            "certificate_action": "raise",
        },
    )
    for fmt, marker in (("json", "net_amount"), ("csv", "net_amount"), ("html", "net_amount")):
        response = _post(
            "certificate_view_and_export",
            {
                "certificate_reference": "ipc-exp-" + reference,
                "export_format": fmt,
                "export_action": "export",
                "include_retention": True,
                "include_delay_damages": True,
            },
        )
        assert response.status_code == 200
        assert marker in response.json()["record"]["export_content"]


def test_reuse_capabilities_persist_a_record():
    for capability, payload in (
        ("audit", {"event": "certificate_issued", "audit_action": "log"}),
        ("billing", {"certificate_reference": "ipc-1", "usage_units": 1, "billing_action": "record_usage"}),
        ("code", {"snippet": "total = quantity * rate", "code_action": "analyze"}),
        ("construction", {"document_text": "contract agreement retention", "construction_action": "analyze"}),
        ("review", {"certificate_reference": "ipc-1", "review_action": "get_reviews"}),
        ("team", {"member_name": "qs-1", "team_action": "list_teams"}),
    ):
        response = _post(capability, payload)
        assert response.status_code == 200, (capability, response.text)
        assert response.json().get("ok") is True, (capability, response.text)
        assert response.json().get("id") is not None


def test_every_capability_is_listed_and_answered():
    response = client.get("/v1/capabilities", headers=AUTH)
    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) == 14
    for item in items:
        assert client.get("/v1/" + item["id"], headers=AUTH).status_code == 200


def test_boq_lines_measure_the_certified_work():
    reference = _ref()
    response = _post(
        "interim_payment_certificates",
        {
            "certificate_number": "ipc-boq-" + reference,
            "contract_reference": reference,
            "boq_lines": [
                {"description": "concrete", "quantity": 10, "rate": 20},
                {"description": "rebar", "quantity": 5, "rate": 40},
            ],
            "certificate_action": "raise",
        },
    )
    assert response.status_code == 200
    record = response.json()["record"]
    assert record["measured_amount"] == 400.0
    assert record["gross_amount"] == 400.0


def test_currency_comes_from_the_declared_locale():
    response = _post(
        "certificate_view_and_export",
        {
            "certificate_reference": "ipc-currency",
            "export_format": "json",
            "export_action": "view",
        },
    )
    assert response.status_code == 200
    assert "AED" in response.json()["record"]["export_content"]


def test_role_matrix_covers_all_five_roles():
    expected = {
        "contracts_manager": True,
        "quantity_surveyor": False,
        "site_engineer": False,
        "finance": True,
        "client_reviewer": False,
    }
    for role, allowed in expected.items():
        response = _post(
            "role_based_permissions",
            {
                "member_name": role + "-1",
                "member_role": role,
                "requested_permission": "approve",
                "permission_action": "check",
            },
        )
        assert response.status_code == 200, role
        assert response.json()["record"]["allowed"] is allowed, role


def test_grounding_query_cites_the_ingested_clause():
    text = "12.2 Retention shall be released on the half-release trigger."
    ingested = _post(
        "contract_document_grounding",
        {
            "document_type": "conditions_of_contract",
            "filename": "conditions-query.txt",
            "source_text": text,
            "grounding_action": "ingest",
        },
    )
    record = ingested.json()["record"]
    response = _post(
        "contract_document_grounding",
        {
            "document_type": "conditions_of_contract",
            "extracted_clauses": record["extracted_clauses"],
            "answer": "retention release",
            "grounding_action": "query",
        },
    )
    assert response.status_code == 200
    answer = response.json()["record"]
    assert "Retention" in answer["answer"]
    assert answer["authority_label"] == "layer 2: documents"
