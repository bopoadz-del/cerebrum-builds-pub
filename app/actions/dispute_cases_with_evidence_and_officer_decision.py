"""Contractor dispute case with evidence and the officer's decision.

READS: case summary, photo/attachment counts and evidence URLs.
WRITES: an evidence summary, an AI-assisted assessment (rule-based; no live
        model connector), and the officer's decision.
NEVER: decides a case without an authorised officer, and never claims a
       model answered when only deterministic extraction ran.
"""

from __future__ import annotations

from typing import Any, Dict, List
from urllib.parse import urlparse

from app.actions._support import empty_request, refusal, success
from app.dispatch import BLOCK_DEFAULT_ACTIONS
from app.security import principal_is_authorized

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "dispute_cases_with_evidence_and_officer_decision"
ENTITY = CAPABILITY_ID
BLOCK_IDS = []
BLOCK_DEFAULT_ACTIONS = {}

DECISIONS = ("pending", "release_to_contractor", "refund_customer", "split")


def _evidence_urls(data: Dict[str, Any]) -> List[str]:
    raw = data.get("evidence_urls")
    if raw in (None, ""):
        return []
    if isinstance(raw, str):
        return [part.strip() for part in raw.split(",") if part.strip()]
    if isinstance(raw, (list, tuple)):
        return [str(item).strip() for item in raw if str(item).strip()]
    return []


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})
    if empty_request(data):
        return success(
            {"reference": data.get("reference"), "status": data.get("status")},
            result={"processed": False, "note": "no input fields supplied"},
        )
    contractor_id = str(data.get("contractor_id") or data.get("reference") or "").strip()
    job_id = str(data.get("job_id") or "").strip()
    summary = str(data.get("case_summary") or "").strip()
    if not contractor_id:
        return refusal("contractor_id is required", field="contractor_id", reason="missing_required")
    if not job_id:
        return refusal("job_id is required", field="job_id", reason="missing_required")
    if not summary:
        return refusal("case_summary is required", field="case_summary", reason="missing_required")

    try:
        photo_count = float(data.get("photo_count") or 0)
        attachment_count = float(data.get("attachment_count") or 0)
    except (TypeError, ValueError):
        return refusal("photo_count and attachment_count must be numbers", field="photo_count")
    if photo_count < 1:
        return refusal("a case needs at least one valid photo", field="photo_count", reason="out_of_range")
    if attachment_count < 0:
        return refusal("attachment_count cannot be negative", field="attachment_count", reason="out_of_range")

    urls = _evidence_urls(data)
    for url in urls:
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return refusal(
                "evidence must be http(s) photo or attachment URLs",
                field="evidence_urls",
                reason="invalid",
            )

    decision = str(data.get("officer_decision") or "pending").strip().lower()
    officer_id = str(data.get("officer_id") or "").strip()
    if decision not in DECISIONS:
        return refusal("officer_decision is not a declared decision", field="officer_decision", allowed=list(DECISIONS))
    if decision != "pending" and not principal_is_authorized(officer_id):
        return refusal(
            "a case decision must name a configured platform officer",
            field="officer_id",
            reason="not_authorized",
        )

    sources = ["case_summary", "photo_count", "attachment_count"] + (["evidence_urls"] if urls else [])
    assessment = {
        "summary": summary[:500],
        "sources": sources,
        "photo_count": photo_count,
        "attachment_count": attachment_count,
        "evidence_urls": urls,
        "confidence": min(1.0, (photo_count + attachment_count) / (photo_count + attachment_count + 1.0)),
        "provider": "none",
        "mode": "rule_based",
        "live_model": False,
        "note": "answers only from the stored case material; no live model connector",
    }

    record = {
        "reference": data.get("reference"),
        "status": data.get("status"),
        "contractor_id": contractor_id,
        "job_id": job_id,
        "case_summary": summary,
        "photo_count": photo_count,
        "attachment_count": attachment_count,
        "officer_decision": decision,
        "officer_id": officer_id or None,
        "decision_rationale": data.get("decision_rationale"),
    }
    return success(
        record,
        result={
            "ai_assessment": assessment,
            "officer_decision": decision,
            "decided_by": officer_id or None,
            "open_decision": (
                "the number of admin/officer accounts was not stated by the owner"
                if decision == "pending" else None
            ),
        },
    )
