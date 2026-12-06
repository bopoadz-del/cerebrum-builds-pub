"""Contract surface: auth, validation, tenancy and concurrency.

These are the invariants the acceptance floor grades, asserted directly
against the HTTP routes and the store. Every check is general: it walks the
declared MODELS instead of naming one capability's values.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

from app import db, store
from app.models import MODELS


def _auth(token: str = "dev-local-token") -> dict:
    return {"Authorization": "Bearer " + token}


def _sample(capability_id: str, skip: str | None = None) -> dict:
    cls = MODELS[capability_id]
    payload = {}
    for name in cls.FIELDS:
        if name == skip:
            continue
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


def _required_field(capability_id: str) -> str | None:
    cls = MODELS[capability_id]
    for name in cls.FIELDS:
        if (cls.CONSTRAINTS.get(name) or {}).get("required"):
            return name
    return None


def _enum_field(capability_id: str) -> str | None:
    cls = MODELS[capability_id]
    for name in cls.FIELDS:
        if (cls.CONSTRAINTS.get(name) or {}).get("allowed_values"):
            return name
    return None


def _fixed_v1_paths() -> list:
    return [
        "/v1/jobs",
        "/v1/catalog",
        "/v1/inventory",
        "/v1/capabilities",
        "/v1/gates",
        "/v1/provenance",
    ]


ENUM_CAPABILITIES = [cid for cid in MODELS if _enum_field(cid)]


def test_every_v1_route_refuses_an_unauthenticated_request(client):
    for path in _fixed_v1_paths():
        assert client.get(path).status_code == 401, path
    for capability_id in MODELS:
        assert client.get("/v1/" + capability_id).status_code == 401, capability_id
        assert (
            client.post("/v1/" + capability_id, json=_sample(capability_id)).status_code
            == 401
        ), capability_id


@pytest.mark.parametrize("capability_id", list(MODELS))
def test_missing_required_field_is_422_naming_the_field(client, capability_id):
    field = _required_field(capability_id)
    assert field is not None, "every capability declares at least one required field"
    response = client.post(
        "/v1/" + capability_id,
        json=_sample(capability_id, skip=field),
        headers=_auth(),
    )
    assert response.status_code == 422, response.text
    body = response.json()
    assert body["rejected_field"] == field
    assert field in str(body)


@pytest.mark.parametrize("capability_id", ENUM_CAPABILITIES)
def test_vocabulary_field_refuses_a_value_outside_it(client, capability_id):
    field = _enum_field(capability_id)
    assert field is not None
    payload = _sample(capability_id)
    payload[field] = "not-a-declared-value"
    response = client.post("/v1/" + capability_id, json=payload, headers=_auth())
    assert response.status_code == 422, response.text
    body = response.json()
    allowed = (MODELS[capability_id].CONSTRAINTS[field])["allowed_values"]
    assert body["rejected_field"] == field
    assert body["allowed_values"] == list(allowed)


@pytest.mark.parametrize("capability_id", list(MODELS))
def test_a_record_is_invisible_to_another_tenant(client, capability_id):
    created = client.post(
        "/v1/" + capability_id, json=_sample(capability_id), headers=_auth()
    )
    assert created.status_code == 200, created.text
    record_id = created.json()["id"]
    other = client.get(
        "/v1/%s/%s" % (capability_id, record_id),
        headers=_auth("dev-local-token-b"),
    )
    assert other.status_code == 404


def test_concurrent_creates_all_store_their_own_record(client):
    writes = max(2 * db.pool_capacity(), store.FASTAPI_SYNC_THREADPOOL)

    def create(index: int):
        return store.save("audit", {"event": "concurrent.%d" % index}, "local")

    with ThreadPoolExecutor(max_workers=writes) as pool:
        stored = list(pool.map(create, range(writes)))
    ids = [record["id"] for record in stored]
    assert len(ids) == writes
    assert len(set(ids)) == writes
    listed = store.list_all("audit", "local")
    assert set(ids) <= {row["id"] for row in listed}


def test_concurrent_http_creates_all_answer_with_their_own_id(client):
    writes = max(2 * db.pool_capacity(), store.FASTAPI_SYNC_THREADPOOL)

    def create(index: int):
        response = client.post(
            "/v1/audit",
            json={"event": "http.concurrent.%d" % index, "category": "system"},
            headers=_auth(),
        )
        assert response.status_code == 200, response.text
        return response.json()["id"]

    with ThreadPoolExecutor(max_workers=writes) as pool:
        ids = list(pool.map(create, range(writes)))
    assert len(set(ids)) == writes
