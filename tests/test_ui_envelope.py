"""Every dispatched answer carries its authority label and formula provenance."""

import os

from fastapi.testclient import TestClient

from app import dispatch, formulas
from app.actions import escrow_payments_and_commission_split as escrow
from app.main import app
from app.models import MODELS

client = TestClient(app)
AUTH = {"Authorization": "Bearer " + os.environ.get("PLATFORM_TOKEN", "dev-local-token")}


def _authority(body):
    assert isinstance(body, dict), body
    authority = body.get("authority")
    assert isinstance(authority, dict), body
    for key in ("layer", "source", "capability_id", "block_ids"):
        assert key in authority, authority
    assert authority["capability_id"]
    assert authority["source"]
    assert isinstance(authority["block_ids"], list)
    return authority


def test_post_answer_carries_authority_and_formula():
    body = client.post(
        "/v1/subcontractor_profiles_and_service_menu",
        json={
            "reference": "env-menu",
            "status": "open",
            "business_name": "Reef Electrical",
            "trade": "electrical",
            "service_name": "Switchboard",
            "price_aud": 480.0,
        },
        headers=AUTH,
    ).json()
    assert body["ok"] is True
    authority = _authority(body)
    assert authority["layer"] == "formula"
    assert "vendor_catalog" in authority["block_ids"]
    assert body["formula"]["formula_id"] == "price_line"
    assert body["formula"]["outputs"]["line_total"] == "480.00"
    assert body["record"]["id"] == body["id"]


def test_authority_and_formula_survive_the_read_path():
    created = client.post(
        "/v1/search",
        json={"reference": "env-search", "status": "open", "query": "plumber", "price_aud": 120, "quantity": 2},
        headers=AUTH,
    ).json()
    assert created["ok"] is True
    assert created["formula"]["formula_id"] == "price_line"
    fetched = client.get("/v1/search/" + created["id"], headers=AUTH)
    assert fetched.status_code == 200
    body = fetched.json()
    _authority(body)
    assert body["formula"]["inputs_digest"] == created["formula"]["inputs_digest"]
    listed = client.get("/v1/search", headers=AUTH).json()
    _authority(listed)
    stored = [row for row in listed["items"] if row["id"] == created["id"]][0]
    assert stored["formula"]["formula_id"] == "price_line"


def test_result_without_computation_still_carries_authority_and_null_formula():
    body = client.post(
        "/v1/search",
        json={"reference": "env-plain", "status": "open", "query": "electrician"},
        headers=AUTH,
    ).json()
    assert body["ok"] is True
    _authority(body)
    assert body["formula"] is None


def test_fail_closed_paths_are_enveloped_too():
    refused = client.post(
        "/v1/search",
        json={"reference": "env-empty", "status": "open", "query": ""},
        headers=AUTH,
    ).json()
    assert refused["ok"] is False
    _authority(refused)
    assert refused["formula"] is None

    rejected = client.post("/v1/search", json={"status": "open"}, headers=AUTH)
    assert rejected.status_code == 422
    body = rejected.json()
    _authority(body)
    assert body["rejected_field"] == "reference"

    placeholder = client.post(
        "/v1/escrow_payments_and_commission_split",
        json={"reference": "env-escrow", "status": "open", "amount_aud": 100},
        headers=AUTH,
    )
    assert placeholder.status_code == 503
    _authority(placeholder.json())


def test_every_capability_read_surface_has_the_same_envelope():
    for capability in MODELS:
        response = client.get("/v1/" + capability, headers=AUTH)
        assert response.status_code == 200, capability
        _authority(response.json())


def test_escrow_split_is_computed_by_the_registry_and_carried_outward():
    envelope = dispatch.dispatch_action(
        escrow.CAPABILITY_ID,
        escrow.handle,
        {
            "reference": "env-split",
            "status": "open",
            "booking_id": "env-split",
            "amount_aud": 250.0,
            "ledger_action": "hold",
            "gst_treatment": "exclusive",
        },
        block_ids=escrow.BLOCK_IDS,
    )
    assert envelope["ok"] is True
    _authority(envelope)
    provenance = envelope["formula"]
    assert provenance["formula_id"] == "commission_split"
    assert provenance["outputs"]["platform_commission"] == "75.00"
    assert provenance["outputs"]["contractor_payout"] == "175.00"
    assert envelope["record"]["platform_commission_aud"] == "75.00"
    assert envelope["record"]["contractor_payout_aud"] == "175.00"


def test_envelope_is_idempotent_not_double_wrapped():
    raw = {"ok": True, "record": {"id": "r1"}, "id": "r1"}
    once = dispatch.result_envelope(raw, capability_id="search", block_ids=["search"])
    twice = dispatch.result_envelope(once, capability_id="search", block_ids=["search"])
    assert twice["record"] == once["record"]
    assert twice["authority"]["capability_id"] == "search"
    assert "envelope" in twice
    merged = dispatch.result_envelope(
        {
            "ok": True,
            "record": {"id": "r2"},
            "authority": {"layer": "kernel", "source": "app.kernel_bridge", "capability_id": "search", "block_ids": []},
            "formula": formulas.provenance(
                formulas.evaluate("price_line", {"unit_price": "5.00"})
            ),
        },
        capability_id="search",
    )
    assert merged["authority"]["layer"] == "kernel"
    assert merged["authority"]["source"] == "app.kernel_bridge"
    assert merged["formula"]["formula_id"] == "price_line"


def test_client_cannot_forge_formula_or_authority_provenance():
    posted = client.post(
        "/v1/search",
        json={
            "reference": "env-forged",
            "status": "open",
            "query": "plumber",
            "formula": {
                "formula_id": "universal:tax_amount_v1",
                "outputs": {"tax": "999.00"},
            },
            "authority": {"layer": "certified", "source": "client", "capability_id": "search", "block_ids": []},
        },
        headers=AUTH,
    ).json()
    assert posted["ok"] is True
    assert posted["formula"] is None
    fetched = client.get("/v1/search/" + posted["id"], headers=AUTH).json()
    assert fetched["formula"] is None
    assert fetched["authority"]["layer"] != "certified"


def test_read_path_keeps_the_authority_that_produced_the_stored_answer():
    created = client.post(
        "/v1/subcontractor_profiles_and_service_menu",
        json={
            "reference": "env-stored-authority",
            "status": "open",
            "business_name": "Broadbeach Plumbing",
            "service_name": "Callout",
            "price_aud": 150,
        },
        headers=AUTH,
    ).json()
    fetched = client.get("/v1/subcontractor_profiles_and_service_menu/" + created["id"], headers=AUTH).json()
    assert fetched["authority"]["layer"] == created["authority"]["layer"]
    assert fetched["authority"]["block_ids"] == created["authority"]["block_ids"]
    assert fetched["authority"]["divergences"] == []
