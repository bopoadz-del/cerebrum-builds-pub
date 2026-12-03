"""Rework regression tests: the graded findings, one test each."""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)
AUTH = {"Authorization": "Bearer " + __import__("os").environ.get("PLATFORM_TOKEN", "dev-local-token")}
AUTH_B = {"Authorization": "Bearer " + __import__("os").environ.get("PLATFORM_TOKEN_B", "dev-local-token-b")}


def _ref(prefix: str) -> str:
    return prefix + "-" + uuid.uuid4().hex[:8]


def _post(capability, payload):
    return client.post("/v1/" + capability, json=payload, headers=AUTH)


def test_settings_read_returns_the_stored_version_not_the_request():
    contract = _ref("settings")
    stored = _post(
        "commercial_settings_control",
        {
            "contract_reference": contract,
            "retention_percentage": 0.07,
            "retention_cap": 900.0,
            "delay_damages_rate": 12.0,
            "delay_damages_cap": 400.0,
            "settings_action": "set",
        },
    )
    assert stored.status_code == 200
    read = _post(
        "commercial_settings_control",
        {
            "contract_reference": contract,
            "retention_percentage": 0.99,
            "delay_damages_rate": 999.0,
            "settings_action": "get",
        },
    )
    assert read.status_code == 200
    record = read.json()["record"]
    assert record["configured"] is True
    assert record["retention_percentage"] == 0.07
    assert record["delay_damages_rate"] == 12.0


def test_delay_damages_answer_moves_with_the_measured_days():
    first = _post(
        "delay_damages_deduction",
        {
            "contract_reference": _ref("delay"),
            "completion_date": "2026-09-01",
            "period_end_date": "2026-09-03",
            "delay_damages_rate": 10.0,
            "delay_damages_cap": 0.0,
        },
    ).json()["record"]
    second = _post(
        "delay_damages_deduction",
        {
            "contract_reference": _ref("delay"),
            "completion_date": "2026-09-01",
            "period_end_date": "2026-09-08",
            "delay_damages_rate": 10.0,
            "delay_damages_cap": 0.0,
        },
    ).json()["record"]
    assert first["days_late"] == 2
    assert second["days_late"] == 7
    assert second["damages_due"] > first["damages_due"]
    assert second["traced_completion_date"] == "2026-09-01"


def test_issue_routes_client_signoff_through_the_certificate_route():
    contract = _ref("signoff")
    number = _ref("ipc")
    base = {
        "certificate_number": number,
        "contract_reference": contract,
        "measured_amount": 500.0,
        "valuation_date": "2026-09-03",
        "completion_date": "2026-09-01",
    }
    for action in ("raise", "review", "approve", "issue"):
        response = _post(
            "interim_payment_certificates",
            {**base, "certificate_action": action, "client_reviewer": "reviewer@client.ae"},
        )
        assert response.status_code == 200
    listed = client.get("/v1/client_reviewer_signoff", headers=AUTH).json()["items"]
    routed = [row for row in listed if row["certificate_reference"] == number]
    assert routed and routed[0]["signoff_action"] == "route"
    assert routed[0]["signoff_decision"] == "pending"
    assert routed[0]["routed_at"]


def test_role_matrix_and_decision_are_reported_with_the_check():
    response = _post(
        "role_based_permissions",
        {
            "member_name": "qs-1",
            "member_role": "quantity_surveyor",
            "requested_permission": "approve",
            "permission_action": "check",
        },
    )
    record = response.json()["record"]
    assert record["allowed"] is False
    assert record["decision"] == "denied"
    assert "approve" not in record["permissions"]
    matrix = record["permission_matrix"]
    if isinstance(matrix, str):
        import json as _json

        matrix = _json.loads(matrix)
    assert set(matrix) == {
        "contracts_manager",
        "quantity_surveyor",
        "site_engineer",
        "finance",
        "client_reviewer",
    }


def test_audit_keeps_the_actor_and_entity_on_the_ledger():
    actor = _ref("actor")
    entity = _ref("entity")
    logged = _post(
        "audit",
        {
            "event": "certificate_issued",
            "entity": entity,
            "actor": actor,
            "detail": "issued to client",
            "audit_action": "log",
        },
    ).json()["record"]
    assert logged["entry_id"]
    queried = _post("audit", {"event": "certificate_issued", "audit_action": "query"}).json()
    assert queried["record"]["ledger_count"] >= 1
    assert actor in queried["record"]["entries"]


def test_review_submit_records_and_reads_back():
    reference = _ref("review")
    submitted = _post(
        "review",
        {
            "certificate_reference": reference,
            "reviewer": "qs-1",
            "rating": 4,
            "review_text": "measured work agreed with the engineer",
            "review_action": "submit_review",
        },
    )
    assert submitted.status_code == 200
    assert submitted.json()["record"]["submitted"] is True
    assert submitted.json()["record"]["review_id"]
    listed = _post(
        "review",
        {"certificate_reference": reference, "review_action": "get_reviews"},
    )
    assert listed.status_code == 200
    assert listed.json()["record"]["reviews"]


def test_team_actions_reach_the_block_and_carry_product_roles():
    name = _ref("team")
    created = _post(
        "team",
        {"team_action": "create_team", "team_name": name, "member_name": "cm-1"},
    )
    assert created.status_code == 200
    team_id = created.json()["record"]["team_id"]
    assert team_id
    invited = _post(
        "team",
        {
            "team_action": "invite_member",
            "team_id": team_id,
            "member_name": "qs@example.com",
            "email": "qs@example.com",
            "member_role": "quantity_surveyor",
        },
    )
    assert invited.status_code == 200
    record = invited.json()["record"]
    assert record["invited"] is True
    assert record["block_role"] == "member"
    members = _post(
        "team",
        {"team_action": "get_members", "team_id": team_id, "member_name": "cm-1"},
    )
    assert members.status_code == 200
    assert members.json()["record"]["member_count"] >= 1


def test_certificate_labels_kernel_formulas_honestly():
    contract = _ref("labels")
    _post(
        "commercial_settings_control",
        {
            "contract_reference": contract,
            "retention_percentage": 0.1,
            "delay_damages_rate": 10.0,
            "delay_damages_cap": 25.0,
            "settings_action": "set",
        },
    )
    response = _post(
        "interim_payment_certificates",
        {
            "certificate_number": _ref("ipc"),
            "contract_reference": contract,
            "measured_amount": 1000.0,
            "valuation_date": "2026-09-05",
            "completion_date": "2026-09-01",
            "certificate_action": "raise",
        },
    )
    record = response.json()["record"]
    assert record["retention_amount"] == 100.0
    assert record["delay_damages_amount"] == 25.0
    assert record["retention_authority_label"] == (
        "layer 3: formulas (kernel universal:tax_amount_v1)"
    )
    assert record["delay_damages_authority_label"] == (
        "layer 3: formulas (kernel universal:late_fee_simple_v1)"
    )
    assert "improvised" not in record["authority_label"]
    assert "kernel" in record["authority_label"]


def test_delay_damages_deduct_only_the_unbilled_increment():
    contract = _ref("increment")
    first = _post(
        "delay_damages_deduction",
        {
            "contract_reference": contract,
            "completion_date": "2026-09-01",
            "period_end_date": "2026-09-11",
            "delay_damages_rate": 10.0,
            "delay_damages_cap": 0.0,
        },
    ).json()["record"]
    second = _post(
        "delay_damages_deduction",
        {
            "contract_reference": contract,
            "completion_date": "2026-09-01",
            "period_end_date": "2026-09-21",
            "delay_damages_rate": 10.0,
            "delay_damages_cap": 0.0,
        },
    ).json()["record"]
    assert first["damages_due"] == 100.0
    assert first["deduction_amount"] == 100.0
    assert second["damages_due"] == 200.0
    assert second["previously_deducted"] == 100.0
    assert second["deduction_amount"] == 100.0
    assert second["traced_completion_date"] == "2026-09-01"


def test_audit_ledger_is_scoped_to_the_authenticated_tenant():
    actor_b = _ref("tenant-b-actor")
    logged = _post(
        "audit",
        {
            "event": "tenant_b_event",
            "entity": _ref("tenant-b-entity"),
            "actor": actor_b,
            "detail": "only tenant b may read this",
            "audit_action": "log",
        },
    )
    assert logged.status_code == 200
    # The same request under tenant B's record is visible to tenant B...
    seen_b = _post("audit", {"event": "tenant_b_event", "audit_action": "query"})
    assert seen_b.status_code == 200
    # ...while tenant A, using tenant B's token, never receives it.
    import json as _json

    from app.main import app as _app
    from fastapi.testclient import TestClient as _TC

    other = _TC(_app)
    answer = other.post(
        "/v1/audit",
        json={"event": "tenant_b_event", "audit_action": "query"},
        headers=AUTH_B,
    ).json()["record"]
    assert actor_b not in _json.dumps(answer["entries"])
    assert answer["ledger_count"] == 0
