"""Contractor field view: the assigned jobs, address and contact number.

A contractor opens this view and sees the jobs assigned to them, each with
the customer's service address and contact number read from the customer
record — the job is theirs, the roster identifies them, and the auth block
checks any contractor key they present.

SCOPE
  READS  the request payload, the auth block, the tenant's bookings,
         dispatch rows and customer records
  WRITES the response only (the route persists it for the caller's tenant)
  NEVER  another contractor's jobs, a customer contact invented when the
         record has none
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from app.contractor_auth import contractor_for
from app.dispatch import execute, ok, refusal
from app.references import reference

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "contractor_field_view"
ENTITY = "contractor_field_view"
BLOCK_IDS = ["auth"]


def _jobs_for(repo: Any, contractor_id: str) -> List[Dict[str, Any]]:
    if repo is None or not hasattr(repo, "bookings"):
        return []
    rows = list(repo.bookings(contractor_id))
    if not rows and hasattr(repo, "dispatches"):
        # A dispatch row carries the booking the office assigned; fall back to
        # the booking row it names so the contractor still sees the address.
        seen = set()
        for dispatch in repo.dispatches(contractor_id):
            booking_id = dispatch.get("booking_id")
            if not booking_id or str(booking_id) in seen:
                continue
            seen.add(str(booking_id))
            for booking in repo.bookings():
                if str(booking.get("id")) == str(booking_id):
                    rows.append(booking)
    jobs: List[Dict[str, Any]] = []
    for booking in rows:
        customer = repo.customer(booking.get("customer_id")) if hasattr(repo, "customer") else None
        customer = customer or {}
        jobs.append({
            "booking_id": booking.get("id"),
            "contractor_id": booking.get("contractor_id"),
            "customer_id": booking.get("customer_id"),
            "customer_name": customer.get("full_name"),
            "service_address": customer.get("service_address"),
            "contact_phone": customer.get("phone"),
            "service": booking.get("service"),
            "rooms": booking.get("rooms"),
            "requested_at": booking.get("requested_at"),
            "status": booking.get("status"),
        })
    jobs.sort(key=lambda row: (str(row.get("requested_at") or ""), str(row.get("booking_id"))))
    return jobs


def handle(payload: Optional[Dict[str, Any]] = None, repo: Any = None) -> Dict[str, Any]:
    data = dict(payload or {})
    token = str(data.get("access_token") or "").strip()
    scoped_to = contractor_for(token) if token else None
    if token and scoped_to is None:
        return {"ok": False, "error": "contractor key is not recognised", "block": "auth"}
    contractor_id = str(data.get("contractor_id") or "").strip()
    if not contractor_id and scoped_to is not None:
        contractor_id = str(scoped_to)
    if not contractor_id:
        return {"ok": True, "record": dict(data), "awaiting_input": True, "field_view": True}

    checked = execute("auth", {"api_key": token or ""}, action="validate")
    if not ok(checked):
        return {"ok": False, "error": refusal(checked), "block": "auth"}
    # A contractor key names exactly one contractor. When it is presented the
    # view is scoped to that person: another contractor's id is refused, and
    # the id is taken from the key, never from the caller.
    if scoped_to is not None:
        if str(contractor_id) != str(scoped_to):
            if contractor_id:
                return {"ok": False,
                        "error": "a contractor may only read their own jobs",
                        "block": "auth"}
            contractor_id = str(scoped_to)

    jobs = _jobs_for(repo, contractor_id)
    record = {
        "contractor_id": contractor_id,
        "booking_id": data.get("booking_id"),
        "service_address": data.get("service_address"),
        "contact_phone": data.get("contact_phone"),
        "requested_at": data.get("requested_at"),
        "status": data.get("status"),
    }
    return {
        "ok": True,
        "record": record,
        "field_view": True,
        "field_ref": reference(contractor_id, *[job.get("booking_id") for job in jobs],
                               prefix="field"),
        "job_count": len(jobs),
        "jobs": jobs,
        "key_check": checked,
        "scoped_to_token": scoped_to is not None,
    }
