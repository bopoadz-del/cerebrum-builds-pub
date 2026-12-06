"""UI contract: every route the shipped console and the operator modules call.

The console discovers capabilities from ``GET /v1/capabilities`` and drives
``/v1/{capability}``; the three React modules add /health, /v1/audit,
/v1/config and /v1/product_core. This file calls each of those routes
in-process and asserts the answer, so a UI that points at a route this
product does not serve fails here before a browser ever opens it.
"""

from __future__ import annotations

import pytest

from app.models import MODELS


def _auth(token: str = "dev-local-token") -> dict:
    return {"Authorization": "Bearer " + token}


def _sample(capability_id: str) -> dict:
    """A payload built from the capability's own declared FIELDS/CONSTRAINTS."""
    cls = MODELS[capability_id]
    payload = {}
    for name in cls.FIELDS:
        rules = cls.CONSTRAINTS.get(name) or {}
        allowed = rules.get("allowed_values")
        if allowed:
            payload[name] = allowed[0]
        elif rules.get("format") == "email":
            payload[name] = "guest@example.com"
        elif rules.get("type") == "date":
            payload[name] = "2026-09-03"
        else:
            payload[name] = "sample"
    return payload


def test_console_page_is_served_at_root(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers.get("content-type", "")
    body = response.text
    assert "Product Platform" in body
    # A facade that lists routes it never calls is not a console: the page
    # must fetch the API it renders.
    assert "fetch(" in body


def test_console_capability_catalogue_is_live(client):
    response = client.get("/v1/capabilities", headers=_auth())
    assert response.status_code == 200
    items = response.json()["items"]
    assert {item["id"] for item in items} == set(MODELS)
    for item in items:
        assert item["fields"], item["id"]


@pytest.mark.parametrize("capability_id", list(MODELS))
def test_ui_capability_route_post_and_list(client, capability_id):
    created = client.post("/v1/" + capability_id, json=_sample(capability_id), headers=_auth())
    assert created.status_code == 200, created.text
    body = created.json()
    assert body["ok"] is True
    assert body["record"]["id"] == body["id"]
    listed = client.get("/v1/" + capability_id, headers=_auth())
    assert listed.status_code == 200
    assert any(row["id"] == body["id"] for row in listed.json()["items"])


def test_ui_fixed_routes_answer(client):
    # These are the fixed routes the console and modules read (runtime,
    # catalogue, audit trail, policy/config, the cited-answer turn).
    for path in ("/health", "/v1/capabilities", "/v1/audit", "/v1/config"):
        response = client.get(path, headers=_auth())
        assert response.status_code == 200, path
    turn = client.post(
        "/v1/product_core",
        json={
            "question": "What is the contract value?",
            "answer_text": "The contract value is 1,250.00.",
            "citation_file": "contract.pdf",
            "citation_location": {"page": 2, "text": "Contract value 1,250.00"},
            "authority_label": "Your documents",
        },
        headers=_auth(),
    )
    assert turn.status_code == 200, turn.text
    result = turn.json()["result"]
    # The answer the UI shows carries the authority layer it came from.
    assert result["authority_label"] == "Your documents"
    assert result["answer"]["claims"][0]["label"] == "Your documents"
    assert result["answer"]["claims"][0]["cited_span_ids"]
