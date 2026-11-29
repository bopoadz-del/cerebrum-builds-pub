"""Offline deterministic review helpers.

No network model is called: the platform runs with no outbound access, so the
document review and case summary are transparent rules over the submitted
record. Every result names the facts it used.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional


def _parse_date(value: Any) -> Optional[date]:
    text = str(value or "").strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%d/%m/%Y"):
        try:
            return datetime.strptime(text[: len(fmt) + 4], fmt).date()
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text[:10]).date()
    except ValueError:
        return None


def review_document(document_type: str, expires_on: Any, document_version: str = "", has_number: bool = False) -> Dict[str, Any]:
    """Recommend approve / reject / needs_more_info with a reason."""
    kind = str(document_type or "").strip()
    if not kind:
        return {"recommendation": "needs_more_info", "reason": "document type is missing"}
    expiry = _parse_date(expires_on)
    if expiry is None:
        return {"recommendation": "needs_more_info", "reason": "expiry date is missing or unreadable"}
    today = date.today()
    if expiry < today:
        return {"recommendation": "reject", "reason": "document expired on %s" % expiry.isoformat()}
    if not str(document_version or "").strip():
        return {"recommendation": "needs_more_info", "reason": "document version is not recorded"}
    if not has_number:
        return {"recommendation": "needs_more_info", "reason": "document number is not present on the upload"}
    return {"recommendation": "approve", "reason": "document is current and complete"}


def expiry_alerts(expires_on: Any, today: Optional[date] = None, window_days: int = 30) -> Dict[str, Any]:
    expiry = _parse_date(expires_on)
    now = today or date.today()
    if expiry is None:
        return {"expires_on": None, "days_remaining": None, "alert": False, "reason": "unreadable expiry"}
    days = (expiry - now).days
    return {
        "expires_on": expiry.isoformat(),
        "days_remaining": days,
        "alert": 0 <= days <= int(window_days),
        "reason": "expiring soon" if 0 <= days <= int(window_days) else ("expired" if days < 0 else "current"),
    }


def summarise_case(description: str, attachments: List[str], timeline: List[Dict[str, Any]], documents_ok: bool) -> Dict[str, Any]:
    """Summarise the case, order the evidence and recommend an outcome."""
    text = " ".join(str(description or "").split())
    evidence = [str(item) for item in attachments if str(item).strip()]
    ordered = sorted(evidence, key=lambda item: (not item.lower().endswith((".jpg", ".jpeg", ".png", ".pdf")), item))
    states = [str(item.get("state") or "") for item in timeline if isinstance(item, dict)]
    completed = any(state in ("completed", "released") for state in states)
    recommendation = "partial_split"
    if completed and documents_ok and evidence:
        recommendation = "release_to_contractor"
    elif not completed:
        recommendation = "refund_customer"
    summary = "Case: %s. Evidence: %d attachment(s). Completed: %s. Documents current: %s." % (
        text[:280] or "no description",
        len(evidence),
        completed,
        documents_ok,
    )
    return {
        "summary": summary,
        "ordered_evidence": ordered,
        "timeline": states,
        "recommendation": recommendation,
    }
