"""Customer browse-and-book by suburb + availability.

READS: suburb, service, chosen contractor, date/time window, budget.
WRITES: task_listing (listing), dispatch_matching (worker/job/match/assign),
        transaction_state_machine (booking lifecycle).
NEVER: assumes a booking-confirmation mode — it is surfaced as the open
       owner decision and the booking stops at "offered".
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from app.actions._support import empty_request, block_call, block_error, as_text, refusal, success
from app.dispatch import BLOCK_DEFAULT_ACTIONS

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "customer_browse_and_book_by_suburb_and_availabil"
ENTITY = CAPABILITY_ID
BLOCK_IDS = ["task_listing", "dispatch_matching", "transaction_state_machine"]
BLOCK_DEFAULT_ACTIONS = {
    "task_listing": BLOCK_DEFAULT_ACTIONS.get("task_listing"),
    "dispatch_matching": BLOCK_DEFAULT_ACTIONS.get("dispatch_matching"),
    "transaction_state_machine": BLOCK_DEFAULT_ACTIONS.get("transaction_state_machine"),
}

CONFIRMATION_OPEN_DECISION = "pending_owner_decision"
LISTING_CATEGORY = "other"


def _number(value: Any) -> Optional[float]:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})
    if empty_request(data):
        return success(
            {"reference": data.get("reference"), "status": data.get("status")},
            result={"processed": False, "note": "no input fields supplied"},
        )
    customer_id = as_text(data.get("customer_id"))
    contractor_id = as_text(data.get("contractor_id"))
    suburb = as_text(data.get("suburb"))
    service = as_text(data.get("service"))
    for field, value in (
        ("customer_id", customer_id),
        ("contractor_id", contractor_id),
        ("suburb", suburb),
        ("service", service),
    ):
        if not value:
            return refusal("%s is required" % field, field=field, reason="missing_required")

    budget_min = _number(data.get("budget_min"))
    budget_max = _number(data.get("budget_max"))
    if budget_min is not None and budget_min < 0:
        return refusal("budget_min cannot be negative", field="budget_min", reason="out_of_range")
    if budget_min is not None and budget_max is not None and budget_max < budget_min:
        return refusal("budget_max must be at least budget_min", field="budget_max", reason="out_of_range")

    booking_ref = as_text(data.get("reference")) or ("booking-%s" % contractor_id)
    budget = None
    if budget_min is not None or budget_max is not None:
        budget = {"min": budget_min or 0.0, "max": budget_max if budget_max is not None else (budget_min or 0.0)}

    listing_payload = {
        "title": "%s in %s" % (service, suburb),
        "description": "Delivery-service booking requested through the customer UI",
        "category": LISTING_CATEGORY,
        "location": {"address": "%s, Queensland, Australia" % suburb},
    }
    if budget is not None:
        listing_payload["budget"] = budget
    ok, listing = block_call("task_listing", listing_payload, action="create")
    if not ok:
        return refusal("task listing refused the booking: " + block_error(listing), block="task_listing")

    ok, worker = block_call(
        "dispatch_matching",
        {
            "worker_id": contractor_id,
            "skills": [service],
            "location": {"suburb": suburb},
            "capacity": 1,
            "reputation": 0.8,
            "active": True,
        },
        action="register_worker",
    )
    if not ok:
        return refusal("dispatch refused the contractor: " + block_error(worker), block="dispatch_matching")

    ok, job = block_call(
        "dispatch_matching",
        {
            "job_id": booking_ref,
            "required_skills": [service],
            "location": {"suburb": suburb},
            "distance_km": 0.0,
        },
        action="register_job",
    )
    if not ok:
        return refusal("dispatch refused the job: " + block_error(job), block="dispatch_matching")

    ok, current = block_call("dispatch_matching", {"job_id": booking_ref}, action="status")
    job_state = str(current.get("state") or "open") if ok else str(job.get("state") or "open")
    if job.get("idempotent") and job_state != "open":
        if job_state not in ("assigned", "accepted", "in_progress"):
            return refusal(
                "the booking is already in state %s" % job_state,
                block="dispatch_matching",
            )
        match = {"count": None, "replayed": True}
        assignment = {"job_id": booking_ref, "worker_id": contractor_id, "state": job_state}
    else:
        ok, match = block_call("dispatch_matching", {"job_id": booking_ref}, action="match")
        if not ok:
            return refusal("dispatch could not match the job: " + block_error(match), block="dispatch_matching")

        ok, assignment = block_call(
            "dispatch_matching",
            {"job_id": booking_ref, "worker_id": contractor_id},
            action="assign",
        )
        if not ok:
            return refusal("dispatch could not assign the contractor: " + block_error(assignment), block="dispatch_matching")

    ok, lifecycle = block_call(
        "transaction_state_machine",
        {
            "entity_id": booking_ref,
            "vertical": "task",
            "event": "post_offers",
            "actor": "provider",
            "transition_id": booking_ref + ":offered",
        },
        action="transition",
    )
    if not ok:
        return refusal("booking lifecycle refused the transition: " + block_error(lifecycle), block="transaction_state_machine")

    mode = as_text(data.get("confirmation_mode")) or CONFIRMATION_OPEN_DECISION
    record = {
        "reference": booking_ref,
        "status": data.get("status"),
        "customer_id": customer_id,
        "contractor_id": contractor_id,
        "suburb": suburb,
        "service": service,
        "booking_date": data.get("booking_date"),
        "start_time": data.get("start_time"),
        "budget_min": budget_min,
        "budget_max": budget_max,
        "confirmation_mode": mode,
        "booking_state": lifecycle.get("state") or "offered",
        "listing_id": listing.get("listing_id"),
        "candidates": match.get("count"),
    }
    return success(
        record,
        result={
            "listing": listing,
            "match": match,
            "assignment": assignment,
            "lifecycle": lifecycle,
            "open_decision": (
                "Booking-confirmation mode (instant self-serve vs admin/dispatcher "
                "approval) was not stated by the owner; the booking is held at "
                "'offered' until that decision is made."
            ),
        },
    )
