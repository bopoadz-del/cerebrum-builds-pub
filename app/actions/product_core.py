"""Core product capability: a cited-answer turn.

The model writes the prose; code checks structure, equality and provenance
and never rewrites it. Every numeral in ``answer_text`` must be a typed span
value the source issued (with its span ID cited) or the result of a certified
formula evaluated by ``app.formulas``. A quotation must appear in the cited
span text. A failed check is a named refusal, never a silent correction.

The turn carries a per-claim authority label and a citation built from the
caller's structured source. The label on the answer tells the operator which
layer answered.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Dict, List

from app.cerebrum_product_kernel.claim_labels import (
    Citation,
    Claim,
    ClaimLabelError,
    LabeledAnswer,
)
from app.formulas import evaluate as evaluate_formula
from app.grounding import extract_spans, ground_answer

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "product_core"
ENTITY = "product_core"
BLOCK_IDS: List[str] = []
BLOCK_DEFAULT_ACTIONS: Dict[str, str] = {}

_HUMAN_TO_LAYER = {
    "Certified": 1,
    "Your documents": 2,
    "Your formula": 3,
    "Your procedure": 4,
}

#: Location keys that name a reference inside the source document. A citation
#: that names none of these points nowhere; the turn is refused rather than
#: shown as cited.
_REFERENCE_KEYS = (
    "reference",
    "page",
    "pages",
    "row",
    "rows",
    "clause",
    "section",
    "article",
    "line",
    "schedule",
    "annex",
    "appendix",
    "paragraph",
    "cell",
    "sheet",
    "table",
    "item",
)

#: Reference kinds the source text itself must contain as a typed identifier
#: span (page numbers are pagination, not body text, and are excluded).
_IDENTIFIER_REFERENCE_KEYS = (
    "clause",
    "section",
    "article",
    "line",
    "schedule",
    "annex",
    "appendix",
    "paragraph",
    "item",
)


def _references(location: Dict[str, Any]) -> List[Dict[str, str]]:
    """Every non-empty reference the citation location names."""
    found: List[Dict[str, str]] = []
    for key in _REFERENCE_KEYS:
        raw = location.get(key)
        if isinstance(raw, (list, tuple)):
            for item in raw:
                text = str(item).strip()
                if text:
                    found.append({"kind": key, "value": text})
            continue
        if raw is None:
            continue
        text = str(raw).strip()
        if text:
            found.append({"kind": key, "value": text})
    return found


#: A reference may name the identifier alone (``7``) or repeat its kind
#: (``Clause 7``); both point at the same identifier span in the source.
_REFERENCE_PREFIX_RE = re.compile(
    r"^(?:clause|section|article|order|line|schedule|annex|appendix|"
    r"paragraph|item|page|row)\s+(.+)$",
    re.IGNORECASE,
)


def _identifier_value(value: str) -> str:
    """The identifier a reference names, without a leading kind word."""

    text = str(value).strip()
    match = _REFERENCE_PREFIX_RE.match(text)
    return match.group(1).strip() if match else text


def _reference_violations(
    references: List[Dict[str, str]], spans: List[Dict[str, Any]]
) -> List[Dict[str, str]]:
    """A clause/section/line reference must exist in the cited source."""
    identifiers = {
        str(span.get("value"))
        for span in spans
        if span.get("kind") == "identifier"
    }
    violations: List[Dict[str, str]] = []
    for reference in references:
        if reference["kind"] not in _IDENTIFIER_REFERENCE_KEYS:
            continue
        if _identifier_value(reference["value"]) not in identifiers:
            violations.append(
                {
                    "kind": "reference_not_in_source",
                    "reference": reference["kind"],
                    "value": reference["value"],
                }
            )
    return violations


def _location(raw: Any) -> Dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
        except ValueError:
            return {"reference": raw}
        return parsed if isinstance(parsed, dict) else {"reference": raw}
    return {}


def _source_text(payload: Dict[str, Any]) -> str:
    """The cited passage text: an explicit field, else the citation location."""
    explicit = payload.get("source_text")
    if isinstance(explicit, str) and explicit.strip():
        return explicit
    location = _location(payload.get("citation_location"))
    for key in ("text", "excerpt", "quote", "value"):
        value = location.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return ""


def handle(payload: Dict[str, Any] | None) -> Dict[str, Any]:
    payload = payload if isinstance(payload, dict) else {}
    question = str(payload.get("question") or "")
    answer_text = str(payload.get("answer_text") or "")
    citation_file = str(payload.get("citation_file") or "")
    label = str(payload.get("authority_label") or "Your documents")
    layer = _HUMAN_TO_LAYER.get(label, 2)
    location = _location(payload.get("citation_location"))
    source = _source_text(payload)

    formula_result = None
    formula_id = str(payload.get("formula_id") or "")
    formula_inputs = payload.get("formula_inputs")
    if formula_id:
        try:
            formula_result = evaluate_formula(
                formula_id, formula_inputs if isinstance(formula_inputs, dict) else {}
            )
        except Exception as exc:  # missing inputs are data, not a crash
            formula_result = {
                "status": "unknown",
                "formula_id": formula_id,
                "error": f"{type(exc).__name__}: {exc}",
            }

    spans = extract_spans(source, citation_file, location)
    references = _references(location)
    formula_grounded = bool(
        isinstance(formula_result, dict) and formula_result.get("status") == "evaluated"
    )
    provenance = {
        "source_sha256": hashlib.sha256(source.encode("utf-8")).hexdigest() if source else "",
        "source_chars": len(source),
        "citation_file": citation_file,
        "references": references,
        "formula_grounded": formula_grounded,
    }

    if answer_text.strip() and not formula_grounded:
        if not source.strip():
            return {
                "ok": False,
                "error": "answer cites no document passage",
                "error_kind": "uncited_answer",
                "rejected_field": "source_text",
            }
        if not references:
            return {
                "ok": False,
                "error": "citation location names no page, row, clause or section",
                "error_kind": "uncited_answer",
                "rejected_field": "citation_location",
            }

    grounding = ground_answer(
        answer_text, spans, formula_result=formula_result, formula_id=formula_id
    )
    reference_violations = (
        _reference_violations(references, grounding["spans"]) if source.strip() else []
    )
    if reference_violations:
        return {
            "ok": False,
            "error": "citation names a reference the cited source does not contain",
            "error_kind": "citation_not_in_source",
            "rejected_field": "citation_location",
            "violations": reference_violations,
        }

    if answer_text.strip() and not grounding["ok"]:
        return {
            "ok": False,
            "error": "answer contains a figure or quotation its cited source does not support",
            "error_kind": "ungrounded_figure",
            "rejected_field": "answer_text",
            "violations": grounding["violations"],
        }

    citation = Citation(file=citation_file, location=location)
    claim = Claim(
        text=answer_text or question or "empty turn",
        layer=layer,
        object_id=citation_file or "turn",
    )
    labeled = LabeledAnswer(claims=[claim], citations=[citation] if citation_file else [])

    try:
        answer = labeled.to_dict()
    except ClaimLabelError as exc:
        return {"ok": False, "error": str(exc), "error_kind": "unlabeled_claim"}

    # The claim's cited span IDs are code-assigned from the checks above; the
    # model may only cite IDs the source issued, never a page or value it wrote.
    answer["claims"][0]["cited_span_ids"] = list(grounding["cited_span_ids"])
    answer["spans"] = grounding["spans"]
    answer["provenance"] = provenance
    answer["grounding"] = {
        "ok": grounding["ok"],
        "authority": grounding["authority"],
        "figure_checks": grounding["figure_checks"],
        "formula_cited": grounding["formula_cited"],
        "violations": grounding["violations"],
    }
    if spans:
        answer["citations"] = [
            {
                "file": citation_file,
                "location": location,
                "references": references,
                "source_sha256": provenance["source_sha256"],
                "span_ids": [span["id"] for span in grounding["spans"]],
            }
        ]

    record = {
        "question": question,
        "answer_text": answer_text,
        "citation_file": citation_file,
        "citation_location": payload.get("citation_location") or "",
        "authority_label": label,
        "formula_id": formula_id,
        "source_text": source,
    }
    result = {
        "answer": answer,
        "formula": formula_result,
        "grounding": {
            "ok": grounding["ok"],
            "authority": grounding["authority"],
            "cited_span_ids": grounding["cited_span_ids"],
            "figure_checks": grounding["figure_checks"],
            "violations": grounding["violations"],
        },
        "authority_label": label,
        "question": question,
        "answer_text": answer_text,
        "cited_span_ids": grounding["cited_span_ids"],
        "provenance": provenance,
    }
    return {
        "ok": True,
        "record": record,
        "id": None,
        "answer": answer,
        "result": result,
        "formula": formula_result,
        "grounding": grounding,
        "authority_label": label,
    }
