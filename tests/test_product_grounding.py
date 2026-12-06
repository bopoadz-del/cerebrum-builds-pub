"""Cited-answer grounding: every figure is a typed span or a formula result."""

from __future__ import annotations

from app.grounding import extract_spans, ground_answer


AUTH = {"Authorization": "Bearer dev-local-token"}


def _turn(**overrides):
    payload = {
        "question": "What is the contract value?",
        "answer_text": "The contract value is SAR 1,250,000.00, payable in 30 days.",
        "citation_file": "contract.pdf",
        "citation_location": '{"page": 7, "clause": "7"}',
        "authority_label": "Your documents",
        "source_text": (
            "Clause 7 Payment: the contract value is SAR 1,250,000.00, "
            "payable in 30 days from invoice."
        ),
    }
    payload.update(overrides)
    return payload


def test_typed_spans_carry_ids_and_types():
    spans = extract_spans("Clause 7: total SAR 1,250,000.00 due 2024-03-31 after 30 days.", "contract.pdf")
    kinds = {span.kind for span in spans}
    assert "money" in kinds
    assert "date" in kinds
    assert "identifier" in kinds
    assert all(span.id.startswith("contract.pdf#s") for span in spans)
    money = next(span for span in spans if span.kind == "money")
    assert money.value == 1250000.0
    assert money.unit == "SAR"


def test_grounded_turn_is_accepted_and_cites_span_ids(client):
    response = client.post("/v1/product_core", json=_turn(), headers=AUTH)
    assert response.status_code == 200, response.text
    body = response.json()
    result = body["result"]
    assert result["grounding"]["ok"] is True
    assert result["cited_span_ids"]
    claim = result["answer"]["claims"][0]
    assert claim["cited_span_ids"] == result["cited_span_ids"]
    assert claim["label"] == "Your documents"
    assert result["answer"]["spans"]


def test_unsupported_figure_is_refused(client):
    payload = _turn(answer_text="The contract value is SAR 9,999,999.00.")
    response = client.post("/v1/product_core", json=payload, headers=AUTH)
    assert response.status_code == 502
    body = response.json()
    assert body["ok"] is False
    assert body["error_kind"] == "ungrounded_figure"


def test_wrong_unit_is_refused(client):
    payload = _turn(answer_text="The contract value is USD 1,250,000.00.")
    response = client.post("/v1/product_core", json=payload, headers=AUTH)
    assert response.status_code == 502
    assert response.json()["error_kind"] == "ungrounded_figure"


def test_quotation_absent_from_source_is_refused(client):
    payload = _turn(answer_text='The contract says "the full amount is due immediately".')
    response = client.post("/v1/product_core", json=payload, headers=AUTH)
    assert response.status_code == 502
    assert response.json()["error_kind"] == "ungrounded_figure"


def test_formula_result_grounds_a_figure_without_a_source_span(client):
    payload = _turn(
        answer_text="Gross profit is 60.",
        formula_id="universal:gross_profit_v1",
        formula_inputs={"revenue": 100, "cogs": 40},
        authority_label="Certified",
        source_text="",
        citation_location="{}",
    )
    response = client.post("/v1/product_core", json=payload, headers=AUTH)
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    assert result["formula"]["status"] == "evaluated"
    assert result["formula"]["value"] == 60
    assert result["grounding"]["ok"] is True


def test_ground_answer_reports_each_figure():
    spans = extract_spans("Value SAR 500, rate 12%.", "memo.txt")
    report = ground_answer("Value SAR 500 at 12%.", spans)
    assert report["ok"] is True
    assert len(report["figure_checks"]) == 2
    assert all(check["supported_by"] == "span" for check in report["figure_checks"])
