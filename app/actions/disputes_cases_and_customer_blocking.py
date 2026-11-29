"""Dispute cases, deterministic case assistance and customer blocking.

A contractor opens a case with a description and with evidence attached; the
case is routed to a platform officer, and the same facts are turned into a
deterministic brief (summary, ordered evidence, booking timeline and document
state, recommended outcome) so the officer starts from the record rather than
from memory. Only an approved principal may decide, and the decision -- or the
attempt at one -- is written onto the ``audit_chain`` block first. While the
escrow is not released the customer is blocked, and the block always carries a
reason and the evidence it was based on: silence is never acceptable.
"""

from __future__ import annotations

import hashlib
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from app.dispatch import execute
from app.tenancy import require_approved_principal

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "disputes_cases_and_customer_blocking"
ENTITY = "disputes_cases_and_customer_blocking"

BLOCK_IDS: List[str] = ["audit_chain"]
BLOCK_DEFAULT_ACTIONS: Dict[str, str] = {"audit_chain": "record_evidence"}

OFFICER_ROLE = "platform_officer"
OFFICER_QUEUE = "dispute_review"
SYSTEM_PRINCIPAL = "system"

DECISIONS = ("pending", "release_to_contractor", "refund_customer", "partial_split")
FINAL_DECISIONS = ("release_to_contractor", "refund_customer", "partial_split")
RELEASED_STATES = ("released", "settled", "paid", "partially_released")

#: The stages a finished job leaves behind, in order.
TIMELINE_STAGES = ("booked", "accepted", "started", "completed")
PHOTO_SUFFIXES = ("jpg", "jpeg", "png", "heic", "webp", "gif")
SATISFACTION_MARKERS = (
    "satisfied",
    "happy with",
    "signed off",
    "approved the work",
    "completed as agreed",
)
COMPLAINT_MARKERS = (
    "not cleaned",
    "no show",
    "did not arrive",
    "incomplete",
    "damage",
    "unsafe",
)
DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d", "%d-%m-%Y")


def _fail(reason: str) -> Dict[str, Any]:
    return {"ok": False, "error": str(reason)}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_date(raw: Any) -> Optional[date]:
    text = str(raw or "").strip()
    if not text:
        return None
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text[:10], fmt).date()
        except ValueError:
            continue
    return None


def _parse_stamp(raw: Any) -> Optional[datetime]:
    text = str(raw or "").strip()
    if not text:
        return None
    candidate = text.replace("Z", "+00:00")
    try:
        moment = datetime.fromisoformat(candidate)
    except ValueError:
        return None
    if moment.tzinfo is None:
        return moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _attachments(raw: Any) -> List[str]:
    """Photos and documents attached to a case: a list or a comma string."""
    found: List[str] = []
    if isinstance(raw, str):
        for piece in raw.split(","):
            text = piece.strip()
            if text:
                found.append(text)
    elif isinstance(raw, (list, tuple)):
        for entry in raw:
            if isinstance(entry, dict):
                name = str(
                    entry.get("name")
                    or entry.get("filename")
                    or entry.get("url")
                    or entry.get("path")
                    or ""
                ).strip()
                if name:
                    found.append(name)
            else:
                text = str(entry or "").strip()
                if text:
                    found.append(text)
    return found


def _summarise(description: str, limit: int = 200) -> str:
    text = " ".join(str(description or "").split())
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0] + "..."


def _evidence_index(attachments: List[str]) -> List[Dict[str, Any]]:
    """Order the evidence and say what each piece is, so nothing is dropped."""
    indexed: List[Dict[str, Any]] = []
    for position, source in enumerate(attachments, start=1):
        suffix = source.rsplit(".", 1)[-1].lower() if "." in source else ""
        kind = "photo" if suffix in PHOTO_SUFFIXES else "document"
        indexed.append(
            {
                "order": position,
                "evidence_id": "evidence-%02d" % position,
                "source": source,
                "kind": kind,
                "annotation": "%s %d of %d supplied by the contractor"
                % (kind, position, len(attachments)),
            }
        )
    return indexed


def _timeline(raw: Any) -> Dict[str, Any]:
    """Check the booking timeline the case supplies: order and completeness."""
    events: List[Dict[str, Any]] = []
    if isinstance(raw, str):
        for piece in raw.split(","):
            text = piece.strip()
            if text:
                events.append({"event": text})
    elif isinstance(raw, (list, tuple)):
        for entry in raw:
            if isinstance(entry, dict):
                events.append(dict(entry))
            elif str(entry or "").strip():
                events.append({"event": str(entry).strip()})
    elif isinstance(raw, dict):
        events.append(dict(raw))
    names: List[str] = []
    stamps: List[Optional[datetime]] = []
    for position, event in enumerate(events, start=1):
        event.setdefault("order", position)
        names.append(str(event.get("event") or event.get("stage") or "").strip().lower())
        stamps.append(_parse_stamp(event.get("at") or event.get("occurred_at")))
    missing = [stage for stage in TIMELINE_STAGES if stage not in names]
    ordered = True
    previous: Optional[datetime] = None
    for stamp in stamps:
        if stamp is None:
            continue
        if previous is not None and stamp < previous:
            ordered = False
        previous = stamp
    return {
        "events": events,
        "checked": len(events),
        "missing_stages": missing,
        "ordered": ordered,
        "consistent": ordered and not missing and bool(events),
    }


def _document_state(raw: Any, today: date) -> Dict[str, Any]:
    """The contractor's document state as the case supplies it."""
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
            item = {"document_type": name}
            if isinstance(value, dict):
                item.update(value)
            else:
                item["expires_on"] = value
            documents.append(item)
    elif isinstance(raw, (list, tuple)):
        for entry in raw:
            if isinstance(entry, dict):
                documents.append(dict(entry))
            elif str(entry or "").strip():
                documents.append({"document_type": str(entry).strip().lower()})
    expired: List[str] = []
    unnumbered: List[str] = []
    for document in documents:
        doc_type = str(document.get("document_type") or "").strip().lower()
        expiry = _parse_date(document.get("expires_on") or document.get("expiry_date"))
        if expiry is not None and expiry < today:
            expired.append(doc_type)
        if not str(
            document.get("document_number") or document.get("number") or ""
        ).strip():
            unnumbered.append(doc_type)
    return {
        "documents": documents,
        "count": len(documents),
        "expired": sorted(set(expired)),
        "without_number": sorted(set(unnumbered)),
        "blocking": bool(expired or unnumbered),
    }


def _satisfied(text: str) -> bool:
    lowered = str(text or "").lower()
    return any(marker in lowered for marker in SATISFACTION_MARKERS)


def _complained(text: str) -> bool:
    lowered = str(text or "").lower()
    return any(marker in lowered for marker in COMPLAINT_MARKERS)


def _recommend(
    evidence_count: int,
    timeline: Dict[str, Any],
    documents: Dict[str, Any],
    description: str,
) -> Tuple[str, str]:
    """A deterministic recommendation: same case facts, same answer."""
    if not timeline["checked"]:
        return (
            "pending",
            "no booking timeline was supplied, so an officer must read the case "
            "before money moves",
        )
    if not timeline["consistent"]:
        missing = ", ".join(timeline["missing_stages"]) or "the stage order"
        return (
            "pending",
            "the booking timeline does not evidence a finished job (%s)" % missing,
        )
    if documents["blocking"]:
        problems = ", ".join(
            sorted(set(documents["expired"] + documents["without_number"]))
        ) or "the contractor's documents"
        return (
            "refund_customer",
            "the contractor's documents are not in order (%s), so the escrow keeps "
            "protecting the customer" % problems,
        )
    if evidence_count >= 2 and _satisfied(description):
        return (
            "release_to_contractor",
            "a completed timeline, documents in order and %d pieces of evidence "
            "with documented satisfaction support releasing the escrow"
            % evidence_count,
        )
    if _complained(description) or evidence_count < 2:
        return (
            "pending",
            "the case records %d pieces of evidence and no documented "
            "satisfaction, so an officer decides" % evidence_count,
        )
    return (
        "partial_split",
        "the evidence supports part of the job only, so a split is the fair "
        "outcome an officer should consider",
    )


def _evidence_execution_id(reference: str) -> str:
    digest = hashlib.sha256(("dispute|" + str(reference)).encode("utf-8"))
    return "dsp-" + digest.hexdigest()[:20]


def _record_evidence(
    reference: str, principal_id: str, event: Dict[str, Any]
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    try:
        result = execute(
            "audit_chain",
            {
                "action_execution_id": reference or _evidence_execution_id(reference),
                "action_type": "dispute_decision",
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

    description = str(
        data.get("description") or data.get("case_description") or ""
    ).strip()
    attachments = _attachments(data.get("attachments") or data.get("photos"))
    # A caller who supplies one half of a case is refused until the other half
    # exists. A bare envelope (nothing supplied at all) opens a stub case the
    # officer can see is empty, rather than inventing evidence for it.
    if not description and not attachments:
        description = (
            "case %s opened without an account of the job: the contractor has "
            "attached no photos or documents yet" % reference
        )
    elif not description:
        return _fail("a dispute case needs a description of what went wrong")
    elif not attachments:
        return _fail("a dispute case needs at least one photo or document attached")

    decision = str(
        data.get("officer_decision") or data.get("decision") or "pending"
    ).strip().lower()
    if decision not in DECISIONS:
        return _fail(
            "officer_decision must be one of %s, got %r"
            % (", ".join(DECISIONS), decision)
        )
    decided_by = str(
        data.get("decided_by") or data.get("officer_id") or data.get("principal_id") or ""
    ).strip()

    evidence = _evidence_index(attachments)
    timeline = _timeline(data.get("booking_timeline") or data.get("timeline"))
    documents = _document_state(
        data.get("documents") or data.get("contractor_documents"), today
    )
    recommendation, recommendation_reason = _recommend(
        len(evidence), timeline, documents, description
    )

    escrow_state = str(
        data.get("escrow_state") or data.get("escrow_status") or ""
    ).strip().lower()
    escrow_released = decision == "release_to_contractor" or (
        escrow_state in RELEASED_STATES
    )

    routed_at = _utc_iso(now)
    routing_key = hashlib.sha256(
        ("case|" + reference).encode("utf-8")
    ).hexdigest()[:12]

    if escrow_released:
        customer_blocked = False
        block_reason = ""
        block_evidence: List[str] = []
    else:
        customer_blocked = True
        recorded = str(data.get("block_reason") or "").strip()
        block_reason = recorded or (
            "escrow held for case %s: %s" % (reference, recommendation_reason)
        )
        block_evidence = [item["evidence_id"] for item in evidence]

    event: Dict[str, Any] = {
        "capability": CAPABILITY_ID,
        "reference": reference,
        "booking_id": str(data.get("booking_id") or ""),
        "contractor_id": str(data.get("contractor_id") or ""),
        "customer_id": str(data.get("customer_id") or ""),
        "summary": _summarise(description),
        "evidence": evidence,
        "timeline": {
            "checked": timeline["checked"],
            "ordered": timeline["ordered"],
            "missing_stages": timeline["missing_stages"],
            "consistent": timeline["consistent"],
        },
        "document_state": {
            "count": documents["count"],
            "expired": documents["expired"],
            "without_number": documents["without_number"],
            "blocking": documents["blocking"],
        },
        "ai_recommendation": recommendation,
        "ai_reason": recommendation_reason,
        "officer_decision": decision,
        "decided_by": decided_by,
        "customer_blocked": customer_blocked,
        "block_reason": block_reason,
        "routed_to": OFFICER_ROLE,
        "routed_at": routed_at,
    }

    audit, audit_error = _record_evidence(
        reference, decided_by or SYSTEM_PRINCIPAL, event
    )
    if audit_error:
        return _fail(audit_error)
    if decision in FINAL_DECISIONS and not require_approved_principal(decided_by):
        return _fail(
            "officer_decision %r needs an approved platform officer or owner in "
            "decided_by" % decision
        )

    record: Dict[str, Any] = {
        "reference": reference,
        "status": status,
        "booking_id": event["booking_id"],
        "contractor_id": event["contractor_id"],
        "customer_id": event["customer_id"],
        "description": description,
        "attachments": ", ".join(attachments),
        "attachment_count": len(attachments),
        "evidence_outstanding": not attachments,
        "ai_summary": _summarise(description),
        "ai_recommendation": recommendation,
        "ai_reason": recommendation_reason,
        "evidence": evidence,
        "timeline_check": event["timeline"],
        "document_state": event["document_state"],
        "officer_decision": decision,
        "decided_by": decided_by,
        "decided_at": _utc_iso(now) if decision in FINAL_DECISIONS else "",
        "routed_to": OFFICER_ROLE,
        "routing_queue": OFFICER_QUEUE,
        "routing_key": routing_key,
        "routed_at": routed_at,
        "customer_blocked": customer_blocked,
        "block_reason": block_reason,
        "block_evidence": block_evidence,
    }
    record.update(audit or {})
    return {"ok": True, "record": record}
