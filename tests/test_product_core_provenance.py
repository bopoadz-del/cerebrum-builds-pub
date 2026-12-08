"""Citation provenance: a cited answer points at a source that exists.

The turn never trusts a label alone. An answer shown as cited must carry the
document passage it was read from, a reference inside that passage (page, row,
clause, section), and the content hash of the passage so the operator can
verify the exact bytes. A clause/section reference the source does not
contain is refused, and a formula-grounded answer is accepted without a source
because the formula result, not a document, issued its figures.
"""

from __future__ import annotations

import hashlib
import json

AUTH = {"Authorization": "Bearer dev-local-token"}


def _payload(**overrides):
    payload = {
        "question": "What does the contract say about payment?",
        "answer_text": "The contract value is 1,250.00, payable in 30 days.",
        "citation_file": "contract.pdf",
        "citation_location": json.dumps({"page": 7, "clause": "7"}),
        "authority_label": "Your documents",
        "source_text": (
            "Clause 7 Payment: the contract value is 1,250.00, "
            "payable in 30 days from invoice."
        ),
    }
    payload.update(overrides)
    return payload


def test_accepted_turn_carries_content_address_and_references(client):
    response = client.post("/v1/product_core", json=_payload(), headers=AUTH)
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    provenance = result["provenance"]
    expected = hashlib.sha256(_payload()["source_text"].encode("utf-8")).hexdigest()
    assert provenance["source_sha256"] == expected
    assert provenance["source_chars"] == len(_payload()["source_text"])
    assert {"kind": "clause", "value": "7"} in provenance["references"]
    assert {"kind": "page", "value": "7"} in provenance["references"]
    citation = result["answer"]["citations"][0]
    assert citation["source_sha256"] == expected
    assert citation["references"] == provenance["references"]


def test_different_sources_have_different_content_addresses(client):
    first = client.post("/v1/product_core", json=_payload(), headers=AUTH).json()["result"]
    second = client.post(
        "/v1/product_core",
        json=_payload(
            answer_text="The contract value is 1,250.00.",
            source_text="Clause 7 Payment: the contract value is 1,250.00.",
        ),
        headers=AUTH,
    ).json()["result"]
    assert first["provenance"]["source_sha256"] != second["provenance"]["source_sha256"]


def test_answer_without_a_document_passage_is_refused(client):
    response = client.post(
        "/v1/product_core",
        json=_payload(source_text="", citation_location=json.dumps({"page": 7})),
        headers=AUTH,
    )
    assert response.status_code == 502
    body = response.json()
    assert body["ok"] is False
    assert body["error_kind"] == "uncited_answer"


def test_citation_location_without_a_reference_is_refused(client):
    response = client.post(
        "/v1/product_core",
        json=_payload(citation_location=json.dumps({})),
        headers=AUTH,
    )
    assert response.status_code == 502
    body = response.json()
    assert body["error_kind"] == "uncited_answer"
    assert body["rejected_field"] == "citation_location"


def test_reference_repeating_its_kind_is_accepted(client):
    # A locator may name the identifier alone or with its kind; both point at
    # the identifier span the source issued.
    response = client.post(
        "/v1/product_core",
        json=_payload(citation_location=json.dumps({"clause": "Clause 7"})),
        headers=AUTH,
    )
    assert response.status_code == 200, response.text
    assert {"kind": "clause", "value": "Clause 7"} in response.json()["result"][
        "provenance"
    ]["references"]


def test_clause_absent_from_the_source_is_refused(client):
    response = client.post(
        "/v1/product_core",
        json=_payload(citation_location=json.dumps({"clause": "12"})),
        headers=AUTH,
    )
    assert response.status_code == 502
    body = response.json()
    assert body["error_kind"] == "citation_not_in_source"
    assert body["violations"][0]["value"] == "12"


def test_formula_grounded_answer_needs_no_document(client):
    response = client.post(
        "/v1/product_core",
        json=_payload(
            answer_text="Gross profit is 60.",
            authority_label="Certified",
            source_text="",
            citation_location=json.dumps({}),
            formula_id="universal:gross_profit_v1",
            formula_inputs={"revenue": 100, "cogs": 40},
        ),
        headers=AUTH,
    )
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    assert result["formula"]["status"] == "evaluated"
    assert result["provenance"]["formula_grounded"] is True
    assert result["provenance"]["source_sha256"] == ""
