"""Edge validation: non-finite numbers, RAG limits, tenant-scoped documents."""

import os

AUTH = {"Authorization": "Bearer " + os.environ.get("PLATFORM_TOKEN", "dev-local-token")}
AUTH_B = {"Authorization": "Bearer " + os.environ.get("PLATFORM_TOKEN_B", "dev-local-token-b")}


def test_nan_and_infinity_are_refused_at_the_edge(client):
    for literal in (b"NaN", b"Infinity", b"-Infinity"):
        body = (
            b'{"reference":"finite","status":"open","query":"x","amount":'
            + literal
            + b"}"
        )
        response = client.post(
            "/v1/search",
            content=body,
            headers={**AUTH, "Content-Type": "application/json"},
        )
        assert response.status_code == 422
        assert response.json()["rejection_reason"] == "invalid_number"
        assert response.json()["authority"]["capability_id"] == "search"
    assert client.get("/v1/search", headers=AUTH).status_code == 200


def test_declared_types_are_enforced_at_the_edge(client):
    bad_date = client.post(
        "/v1/booking_search_and_lifecycle",
        json={"reference": "bad-date", "status": "open", "booking_date": "not-a-date"},
        headers=AUTH,
    )
    assert bad_date.status_code == 422
    assert bad_date.json()["rejected_field"] == "booking_date"
    assert bad_date.json()["rejection_reason"] == "invalid_format"


def test_rag_limit_is_bounded_not_a_500(client):
    huge = client.get("/v1/rag/query?q=x&limit=999999", headers=AUTH)
    assert huge.status_code == 200
    assert huge.json()["ok"] is True
    assert huge.json()["authority"]["layer"] == "documents"
    bad = client.post("/v1/rag/query", json={"query": "x", "limit": "abc"}, headers=AUTH)
    assert bad.status_code == 422
    assert bad.json()["ok"] is False


def test_rag_documents_are_content_addressed_within_a_tenant(client):
    one = client.post("/v1/rag/ingest", json={"text": "identical source", "title": "A"}, headers=AUTH)
    two = client.post("/v1/rag/ingest", json={"text": "identical source", "title": "B"}, headers=AUTH_B)
    assert one.status_code == 200 and two.status_code == 200
    assert one.json()["id"] != two.json()["id"]
    hits = client.get("/v1/rag/query?q=identical", headers=AUTH_B).json()["hits"]
    assert [hit["title"] for hit in hits] == ["B"]


def test_scheme_relative_and_traversal_targets_are_refused(client):
    relative = client.post(
        "/v1/webhook",
        json={"reference": "ssrf", "status": "open", "url": "//evil.example/hook", "event": "x"},
        headers=AUTH,
    )
    assert relative.status_code == 200
    assert relative.json()["ok"] is False
    assert relative.json()["authority"]["source"]

    traversal = client.post(
        "/v1/local_drive",
        json={"reference": "escape", "status": "open", "path": "../../etc"},
        headers=AUTH,
    )
    assert traversal.status_code == 200
    assert traversal.json()["ok"] is False
