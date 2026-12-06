"""Writer-authored contract tests: one record per capability, tenancy, refusals."""

from __future__ import annotations

import pytest

from app import store
from app.models import MODELS


def _auth(token: str = "dev-local-token") -> dict:
    return {"Authorization": "Bearer " + token}


def _payload(capability_id: str) -> dict:
    cls = MODELS[capability_id]
    payload = {}
    for name in cls.FIELDS:
        rules = cls.CONSTRAINTS.get(name) or {}
        if rules.get("allowed_values"):
            payload[name] = rules["allowed_values"][0]
        elif rules.get("format") == "email":
            payload[name] = "guest@example.com"
        else:
            payload[name] = "sample"
    return payload


@pytest.mark.parametrize("capability_id", list(MODELS))
def test_one_record_round_trip(client, capability_id):
    payload = _payload(capability_id)
    created = client.post("/v1/" + capability_id, json=payload, headers=_auth())
    assert created.status_code == 200, created.text
    body = created.json()
    assert body["ok"] is True
    assert body["record"]["id"] == body["id"]
    listed = client.get("/v1/" + capability_id, headers=_auth())
    assert listed.status_code == 200
    items = listed.json()["items"]
    assert any(item["id"] == body["id"] for item in items)
    fetched = client.get("/v1/%s/%s" % (capability_id, body["id"]), headers=_auth())
    assert fetched.status_code == 200
    assert fetched.json()["record"]["id"] == body["id"]
    missing = client.get("/v1/%s/999999" % capability_id, headers=_auth())
    assert missing.status_code == 404


def test_every_v1_route_requires_a_bearer(client):
    for capability_id in MODELS:
        assert client.post("/v1/" + capability_id, json={}).status_code == 401
        assert client.get("/v1/" + capability_id).status_code == 401


def test_missing_required_field_is_422(client):
    response = client.post("/v1/product_core", json={}, headers=_auth())
    assert response.status_code == 422
    assert response.json()["rejected_field"] == "question"


def test_enum_field_refuses_outside_vocabulary(client):
    payload = _payload("audit")
    payload["category"] = "not-a-category"
    response = client.post("/v1/audit", json=payload, headers=_auth())
    assert response.status_code == 422
    assert response.json()["rejection_reason"] == "not_allowed"


def test_cross_tenant_record_is_404(client):
    payload = _payload("audit")
    created = client.post("/v1/audit", json=payload, headers=_auth("dev-local-token-b"))
    assert created.status_code == 200
    record_id = created.json()["id"]
    assert client.get("/v1/audit/%s" % record_id, headers=_auth()).status_code == 404
    assert all(row["id"] != record_id for row in store.list_all("audit", "local"))


def test_block_failure_fails_closed_and_persists_nothing(client, monkeypatch):
    from app.actions import audit as audit_handler

    def _boom(*_args, **_kwargs):
        return {"status": "error", "block": "audit", "error": "forced failure"}

    monkeypatch.setattr(audit_handler, "execute", _boom)
    before = len(store.list_all("audit", "local"))
    response = client.post("/v1/audit", json=_payload("audit"), headers=_auth())
    assert response.status_code == 502
    assert response.json()["ok"] is False
    assert len(store.list_all("audit", "local")) == before


def test_kernel_formula_is_evaluated_by_code():
    from app.formulas import evaluate

    result = evaluate("universal:gross_profit_v1", {"revenue": 100, "cogs": 40})
    assert result["status"] == "evaluated"
    assert result["value"] == 60
    assert result["authority"] == "certified"
    missing = evaluate("universal:gross_profit_v1", {})
    assert missing["status"] == "unknown"
    assert missing["missing_inputs"] == ["revenue", "cogs"]


def test_product_core_carries_claim_label_and_citation(client):
    payload = _payload("product_core")
    payload["authority_label"] = "Your documents"
    payload["citation_file"] = "contract.pdf"
    response = client.post("/v1/product_core", json=payload, headers=_auth())
    assert response.status_code == 200
    assert response.json()["record"]["authority_label"] == "Your documents"
