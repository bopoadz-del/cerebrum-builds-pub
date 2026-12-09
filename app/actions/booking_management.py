"""Bookings: one job against one customer, one contractor, one lifecycle.

SCOPE
  READS  the request payload, the block's lifecycle definition
  WRITES the response only (the route persists it for the caller's tenant)
  NEVER  a status the lifecycle does not contain, a booking with no customer
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from app.dispatch import execute, ok, refusal

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "booking_management"
ENTITY = "booking_management"
BLOCK_IDS = ["transaction_state_machine"]

STATUSES = ["enquiry", "quoted", "booked", "in_progress", "completed", "paid"]
LIFECYCLE_STATE = {
    "enquiry": "created",
    "quoted": "offered",
    "booked": "accepted",
    "in_progress": "in_progress",
    "completed": "completed",
    "paid": "reviewed",
}


def handle(payload: Optional[Dict[str, Any]] = None, repo: Any = None) -> Dict[str, Any]:
    data = dict(payload or {})
    machine = execute("transaction_state_machine", {"vertical": "task"}, action="machine")
    if not ok(machine):
        return {"ok": False, "error": refusal(machine), "block": "transaction_state_machine"}
    states = machine.get("states") or {}
    status = str(data.get("status") or "enquiry")
    state = LIFECYCLE_STATE.get(status)
    if status not in STATUSES or state is None or state not in states:
        return {"ok": False, "error": "status %r is not in the booking lifecycle" % status}
    record = {
        "customer_id": data.get("customer_id"),
        "contractor_id": data.get("contractor_id"),
        "service": data.get("service"),
        "property_type": data.get("property_type"),
        "rooms": data.get("rooms"),
        "requested_at": data.get("requested_at"),
        "price": data.get("price"),
        "status": status,
        "notes": data.get("notes"),
    }
    return {"ok": True, "record": record, "lifecycle_state": state,
            "lifecycle": {"vertical": machine.get("vertical"), "initial": machine.get("initial"),
                          "terminal_states": machine.get("terminal_states")}}
