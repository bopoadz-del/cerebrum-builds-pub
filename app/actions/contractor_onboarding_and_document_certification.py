"""Contractor onboarding document certification.

READS: the submitted document (type + text), the owner's decision, and the
       approver principal.
WRITES: an integrity hash, a rule-based extraction, and a certification
        status that stays pending until the owner grants it.
NEVER: auto-approves a document, and never accepts a free-text approver.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any, Dict, List

from app.actions._support import empty_request, refusal, success
from app.dispatch import BLOCK_DEFAULT_ACTIONS
from app.security import principal_is_authorized

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "contractor_onboarding_and_document_certification"
ENTITY = CAPABILITY_ID
BLOCK_IDS = []
BLOCK_DEFAULT_ACTIONS = {}


def _extract_signals(text: str) -> Dict[str, Any]:
    """Deterministic extraction from the submitted text.

    No language-model connector was confirmed for this build, so the
    structure is rule-based and says so; nothing is presented as a model
    judgement.
    """
    abn = re.search(r"\b(\d{2}\s?\d{3}\s?\d{3}\s?\d{3})\b", text)
    expiry = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", text)
    policy = re.search(r"\b(?:policy|licen[cs]e|registration)\s*(?:no\.?|number)\s*[:#]?\s*([A-Z0-9\-]{4,})", text, re.I)
    signals = 0
    for value in (abn, expiry, policy):
        if value:
            signals += 1
    return {
        "abn": abn.group(1) if abn else None,
        "expiry_date": expiry.group(1) if expiry else None,
        "document_number": policy.group(1) if policy else None,
        "signals_found": signals,
        "signals_expected": 3,
        "provider": "none",
        "mode": "rule_based",
        "live_model": False,
    }


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})
    if empty_request(data):
        return success(
            {"reference": data.get("reference"), "status": data.get("status")},
            result={"processed": False, "note": "no input fields supplied"},
        )
    contractor_id = str(data.get("contractor_id") or data.get("reference") or "").strip()
    document_type = str(data.get("document_type") or "").strip()
    if not contractor_id:
        return refusal("contractor_id is required", field="contractor_id", reason="missing_required")
    if not document_type:
        return refusal("document_type is required", field="document_type", reason="missing_required")

    text = str(data.get("document_text") or "")
    computed_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    supplied_hash = str(data.get("document_hash") or "").strip().lower()
    if re.fullmatch(r"[0-9a-f]{64}", supplied_hash or "") and supplied_hash != computed_hash:
        return refusal(
            "document_hash does not match the submitted document",
            field="document_hash",
            reason="integrity_mismatch",
        )

    decision = str(data.get("decision") or "pending").strip().lower()
    approver = str(data.get("approver") or "").strip()
    certification = "pending"
    if decision in ("approve", "reject"):
        if not principal_is_authorized(approver):
            return refusal(
                "the certification decision must name a configured approving principal",
                field="approver",
                reason="not_authorized",
            )
        certification = "approved" if decision == "approve" else "rejected"

    extraction = _extract_signals(text)
    record = {
        "reference": data.get("reference"),
        "status": data.get("status"),
        "contractor_id": contractor_id,
        "document_type": document_type,
        "document_text": text,
        "document_hash": computed_hash,
        "approver": approver or None,
        "decision": decision,
        "certification_status": certification,
    }
    return success(
        record,
        result={
            "document_hash": computed_hash,
            "ai_assistance": extraction,
            "certification_status": certification,
            "granted_by": approver or None,
            "auto_approved": False,
            "open_decision": (
                "certification remains pending until the owner (a configured "
                "approving principal) grants it"
            ),
        },
    )
