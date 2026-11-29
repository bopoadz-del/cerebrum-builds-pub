"""Certification review, requirement checklists and the evidence chain.

A document is reviewed deterministically (type, number, expiry) and only the
owner-granter decides: an approval, a rejection or a re-upload request names a
principal the platform has approved, and every attempt is written onto the
tamper-evident ``audit_chain`` block before this handler answers. If the chain
cannot record the decision, the decision does not happen.
"""

from __future__ import annotations

import hashlib
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from app.dispatch import execute
from app.tenancy import require_approved_principal

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "compliance_certification_and_audit"
ENTITY = "compliance_certification_and_audit"

BLOCK_IDS: List[str] = ["audit_chain"]
BLOCK_DEFAULT_ACTIONS: Dict[str, str] = {"audit_chain": "record_evidence"}

DOCUMENT_TYPES = (
    "certificate",
    "police_check",
    "public_liability_insurance",
    "child_clearance",
    "trade_licence",
)

#: What each service/job type asks for before its contractor may be booked.
REQUIREMENTS: Dict[str, Tuple[str, ...]] = {
    "general": ("certificate",),
    "general_cleaning": ("police_check",),
    "end_of_lease_cleaning": ("police_check", "public_liability_insurance"),
    "childcare": ("child_clearance", "police_check"),
    "aged_care": ("police_check", "certificate"),
    "electrical": ("trade_licence", "public_liability_insurance"),
    "plumbing": ("trade_licence", "public_liability_insurance"),
    "building": ("trade_licence", "public_liability_insurance", "certificate"),
    "gardening": ("public_liability_insurance",),
    "handyman": ("public_liability_insurance", "certificate"),
}

DEFAULT_REQUIREMENTS = REQUIREMENTS["general"]

DECISIONS = ("pending", "approve", "reject", "request_reupload")
FINAL_DECISIONS = ("approve", "reject", "request_reupload")
SYSTEM_PRINCIPAL = "system"
DEFAULT_DOCUMENT_VERSION = "v1"
EXPIRY_WINDOW_DAYS = 30
DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d", "%d-%m-%Y")


def _fail(reason: str) -> Dict[str, Any]:
    return {"ok": False, "error": str(reason)}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_date(raw: Any) -> Optional[date]:
    """A declared expiry date; unreadable text is not a date."""
    text = str(raw or "").strip()
    if not text:
        return None
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text[:10], fmt).date()
        except ValueError:
            continue
    return None


def _number(document: Dict[str, Any]) -> str:
    return str(
        document.get("document_number") or document.get("number") or ""
    ).strip()


def _documents(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Documents supplied for review: a list, a mapping, or a comma string."""
    raw = data.get("documents")
    documents: List[Dict[str, Any]] = []
    if isinstance(raw, str):
        for piece in raw.split(","):
            name = piece.strip().lower()
            if name:
                documents.append({"document_type": name})
    elif isinstance(raw, dict):
        for key, value in raw.items():
            name = str(key or "").strip().lower()
            if not name:
                continue
            if isinstance(value, dict):
                item = {"document_type": name}
                item.update(value)
            else:
                item = {"document_type": name, "expires_on": value}
            documents.append(item)
    elif isinstance(raw, (list, tuple)):
        for entry in raw:
            if isinstance(entry, dict):
                documents.append(dict(entry))
            elif str(entry or "").strip():
                documents.append({"document_type": str(entry).strip().lower()})
    declared_type = str(data.get("document_type") or "").strip().lower()
    if declared_type:
        current = {"document_type": declared_type}
        for key in (
            "expires_on",
            "expiry_date",
            "document_number",
            "document_version",
            "document_url",
        ):
            if data.get(key) not in (None, ""):
                current[key] = data.get(key)
        documents.insert(0, current)
    return documents


def _latest_by_type(documents: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """The best document of each type: the one that expires last."""
    chosen: Dict[str, Dict[str, Any]] = {}
    for document in documents:
        doc_type = str(document.get("document_type") or "").strip().lower()
        if not doc_type:
            continue
        current = chosen.get(doc_type)
        if current is None:
            chosen[doc_type] = document
            continue
        mine = _parse_date(document.get("expires_on") or document.get("expiry_date"))
        theirs = _parse_date(current.get("expires_on") or current.get("expiry_date"))
        if (mine or date.min) > (theirs or date.min):
            chosen[doc_type] = document
    return chosen


def review_document(
    document: Dict[str, Any], service_type: str, today: date
) -> Tuple[str, str]:
    """approve / reject / needs_more_info, with the reason it was reached."""
    if not document:
        return "needs_more_info", "no document was supplied for review"
    doc_type = str(document.get("document_type") or "").strip().lower()
    if not doc_type:
        return "needs_more_info", "the document type is missing"
    if doc_type not in DOCUMENT_TYPES:
        return (
            "needs_more_info",
            "document type %r is not one the platform accepts (%s)"
            % (doc_type, ", ".join(DOCUMENT_TYPES)),
        )
    required = REQUIREMENTS.get(service_type, DEFAULT_REQUIREMENTS)
    if service_type and doc_type not in required:
        return (
            "needs_more_info",
            "a %s is not on the checklist for %s, which asks for %s"
            % (doc_type, service_type, ", ".join(required)),
        )
    number = _number(document)
    if not number:
        return "needs_more_info", "the document number is missing"
    expiry = _parse_date(document.get("expires_on") or document.get("expiry_date"))
    if expiry is None:
        return "needs_more_info", "the expiry date is missing or unreadable"
    if expiry < today:
        return "reject", "the document expired on %s" % expiry.isoformat()
    return (
        "approve",
        "in date until %s and numbered %s" % (expiry.isoformat(), number),
    )


def certification_gaps(
    service_type: str, documents: List[Dict[str, Any]], today: date
) -> List[Dict[str, Any]]:
    """Every reason this contractor is not yet certifiable for the job type."""
    required = REQUIREMENTS.get(service_type, DEFAULT_REQUIREMENTS)
    available = _latest_by_type(documents)
    gaps: List[Dict[str, Any]] = []
    for doc_type in required:
        document = available.get(doc_type)
        if document is None:
            gaps.append({"document_type": doc_type, "gap": "missing"})
            continue
        version = str(document.get("document_version") or "")
        expiry = _parse_date(document.get("expires_on") or document.get("expiry_date"))
        if expiry is None:
            gaps.append(
                {
                    "document_type": doc_type,
                    "gap": "expiry_unknown",
                    "document_version": version,
                }
            )
        elif expiry < today:
            gaps.append(
                {
                    "document_type": doc_type,
                    "gap": "expired",
                    "expires_on": expiry.isoformat(),
                    "document_version": version,
                }
            )
        elif not _number(document):
            gaps.append(
                {
                    "document_type": doc_type,
                    "gap": "document_number_missing",
                    "document_version": version,
                }
            )
    return gaps


def expiring_documents(
    documents: List[Dict[str, Any]], today: date, horizon: int = EXPIRY_WINDOW_DAYS
) -> List[Dict[str, Any]]:
    """Documents still in date but expiring inside the horizon."""
    soon: List[Dict[str, Any]] = []
    for doc_type, document in sorted(_latest_by_type(documents).items()):
        expiry = _parse_date(document.get("expires_on") or document.get("expiry_date"))
        if expiry is None:
            continue
        days = (expiry - today).days
        if 0 <= days <= horizon:
            soon.append(
                {
                    "document_type": doc_type,
                    "expires_on": expiry.isoformat(),
                    "days_remaining": days,
                    "document_version": str(document.get("document_version") or ""),
                }
            )
    return sorted(soon, key=lambda item: (item["days_remaining"], item["document_type"]))


def _evidence_execution_id(reference: str) -> str:
    digest = hashlib.sha256(("certification|" + str(reference)).encode("utf-8"))
    return "cert-" + digest.hexdigest()[:20]


def _record_evidence(
    reference: str, principal_id: str, event: Dict[str, Any]
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Write the decision onto the tamper-evident chain. Never optional."""
    try:
        result = execute(
            "audit_chain",
            {
                "action_execution_id": reference or _evidence_execution_id(reference),
                "action_type": "certification_decision",
                "principal_id": principal_id or SYSTEM_PRINCIPAL,
                "payload": event,
            },
            action=BLOCK_DEFAULT_ACTIONS["audit_chain"],
        )
    except Exception as exc:  # noqa: BLE001 -- an unrecorded decision is a refusal
        return None, "audit_chain could not record the decision: %s" % (str(exc)[:200],)
    if not isinstance(result, dict):
        return None, "audit_chain returned no evidence record"
    if result.get("status") == "error" or result.get("error"):
        return None, "audit_chain refused the evidence: %s" % (
            str(result.get("error") or "unknown error")[:200],
        )
    record = result.get("record") if isinstance(result.get("record"), dict) else {}
    return {
        "audit_evidence_id": str(record.get("id") or ""),
        "audit_chain_hash": str(record.get("chain_hash") or ""),
        "audit_previous_hash": str(record.get("previous_hash") or ""),
        "audit_created_at": str(record.get("created_at") or ""),
        "audit_action_execution_id": str(
            record.get("action_execution_id") or reference
        ),
    }, None


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})
    reference = str(data.get("reference") or "sample")
    status = str(data.get("status") or "open")
    now = _utc_now()
    today = now.date()

    service_type = str(
        data.get("service_type") or data.get("job_type") or "general"
    ).strip().lower()
    contractor_id = str(data.get("contractor_id") or data.get("provider_id") or "")
    documents = _documents(data)
    document = documents[0] if documents else {}

    recommendation, recommendation_reason = review_document(
        document, service_type, today
    )
    gaps = certification_gaps(service_type, documents, today)
    expiring = expiring_documents(documents, today)

    decision = str(data.get("decision") or "pending").strip().lower()
    if decision not in DECISIONS:
        return _fail(
            "decision must be one of %s, got %r" % (", ".join(DECISIONS), decision)
        )
    decided_by = str(
        data.get("decided_by") or data.get("principal_id") or data.get("actor") or ""
    ).strip()
    document_version = str(
        data.get("document_version")
        or document.get("document_version")
        or DEFAULT_DOCUMENT_VERSION
    )
    decision_reason = str(
        data.get("decision_reason")
        or data.get("reason")
        or (recommendation_reason if decision != "pending" else "")
    )
    decided_at = _utc_iso(now) if decision != "pending" else ""
    requirement_checklist = list(REQUIREMENTS.get(service_type, DEFAULT_REQUIREMENTS))

    event: Dict[str, Any] = {
        "capability": CAPABILITY_ID,
        "reference": reference,
        "contractor_id": contractor_id,
        "service_type": service_type,
        "requirement_checklist": requirement_checklist,
        "document": dict(document),
        "document_version": document_version,
        "ai_recommendation": recommendation,
        "ai_reason": recommendation_reason,
        "decision": decision,
        "decision_reason": decision_reason,
        "decided_by": decided_by,
        "decided_at": decided_at,
        "gaps": gaps,
        "expiring": expiring,
    }

    evidence, audit_error = _record_evidence(
        reference, decided_by or SYSTEM_PRINCIPAL, event
    )
    if audit_error:
        return _fail(audit_error)
    if decision in FINAL_DECISIONS and not require_approved_principal(decided_by):
        return _fail(
            "decision %r needs an approved owner-granter principal in decided_by"
            % decision
        )

    record: Dict[str, Any] = {
        "reference": reference,
        "status": status,
        "contractor_id": contractor_id,
        "service_type": service_type,
        "document_type": str(document.get("document_type") or ""),
        "document_version": document_version,
        "expires_on": str(
            document.get("expires_on") or document.get("expiry_date") or ""
        ),
        "ai_recommendation": recommendation,
        "ai_reason": recommendation_reason,
        "decision": decision,
        "decision_reason": decision_reason,
        "decided_by": decided_by,
        "decided_at": decided_at,
        "requirement_checklist": requirement_checklist,
        "certification_blocked": bool(gaps),
        "gaps": gaps,
        "gap_count": len(gaps),
        "expiring_in_days": EXPIRY_WINDOW_DAYS,
        "expiring_documents": expiring,
        "reviewed_on": today.isoformat(),
    }
    record.update(evidence or {})
    return {"ok": True, "record": record}
