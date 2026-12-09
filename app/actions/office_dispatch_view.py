"""Office dispatch: incoming and upcoming jobs, assigned to a contractor.

The office-assign path is the primary one: the dispatcher picks one of the
roster contractors (or asks for a recommendation) and the job is tied to
that contractor. The claim pool stays a clearly marked option, never the
default.

SCOPE
  READS  the request payload, the tenant's contractor roster and dispatch rows
  WRITES the response only (the route persists it for the caller's tenant)
  NEVER  an unassigned job reported as assigned, a fabricated contractor score
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from app.dispatch import execute, ok, refusal

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "office_dispatch_view"
ENTITY = "office_dispatch_view"
BLOCK_IDS = ["dispatch_matching"]


def _norm(value: Any) -> str:
    return str(value or "").strip().lower()


# The dispatch board's buckets. A job's status decides where it sits and
# what the office does next; the board never shows two statuses in one
# bucket, so a dispatcher reads the queue rather than re-deriving it.
DISPATCH_STAGES: Dict[str, str] = {
    "incoming": "intake",
    "upcoming": "scheduled",
    "assigned": "scheduled",
    "completed": "closed",
    "enquiry": "intake",
    "quoted": "intake",
    "booked": "scheduled",
    "in_progress": "on_site",
    "paid": "closed",
}


def _stage(status: str, assigned: bool) -> Dict[str, str]:
    """Bucket a dispatch row from its own status and assignment state.

    The status names the lifecycle bucket; who does the next piece of work
    depends on whether a contractor is already tied to the job, so an
    assigned job is never labelled as still needing an assignment.
    """
    stage = DISPATCH_STAGES.get(_norm(status))
    if stage is None:
        stage = "scheduled" if assigned else "intake"
    if stage == "closed":
        next_action = "none"
    elif not assigned:
        next_action = "assign"
    elif stage == "on_site":
        next_action = "close_out"
    else:
        next_action = "monitor"
    return {"stage": stage, "next_action": next_action}


def _candidate(contractor: Dict[str, Any], suburb: str, skill: str,
               load: int) -> Dict[str, Any]:
    """A transparent ranking row: fit, locality and current load, each shown."""
    specialties = _norm(contractor.get("specialties"))
    service_area = _norm(contractor.get("service_area"))
    skills = [part.strip() for part in specialties.replace(";", ",").split(",") if part.strip()]
    skill_match = bool(skill) and any(skill in item or item in skill for item in skills)
    area_match = bool(suburb) and suburb in service_area
    capacity = contractor.get("capacity")
    try:
        capacity_value = max(1, int(capacity))
    except (TypeError, ValueError):
        capacity_value = 1
    return {
        "contractor_id": contractor.get("id"),
        "full_name": contractor.get("full_name"),
        "service_area": contractor.get("service_area"),
        "skill_match": skill_match,
        "area_match": area_match,
        "load": load,
        "capacity": capacity_value,
        "at_capacity": load >= capacity_value,
        "active": contractor.get("active") in (True, 1, "1", "true", "True"),
    }


def _rank(candidates: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    def key(row: Dict[str, Any]):
        return (
            1 if row["active"] else 0,
            0 if row["at_capacity"] else 1,
            1 if row["area_match"] else 0,
            1 if row["skill_match"] else 0,
            -row["load"],
        )

    return sorted(candidates, key=key, reverse=True)


def _board(repo: Any) -> List[Dict[str, Any]]:
    """The office board: incoming and upcoming jobs, one line per job.

    A line joins the booking (service, requested time, price, status) with
    its customer and the contractor already tied to it. A dispatch row the
    office wrote for the same booking wins on request time and status, so a
    reassignment shows the latest state; a dispatch row with no booking
    behind it still appears, because the office queued it.
    """
    if repo is None:
        return []
    bookings = list(repo.bookings()) if hasattr(repo, "bookings") else []
    dispatches = list(repo.dispatches()) if hasattr(repo, "dispatches") else []
    roster = {}
    if hasattr(repo, "contractors"):
        for person in repo.contractors():
            roster[str(person.get("id"))] = person.get("full_name")
    dispatch_by_booking: Dict[str, Dict[str, Any]] = {}
    for row in dispatches:
        key = str(row.get("booking_id") or "")
        if not key:
            continue
        # list_all is oldest first; a reassignment is the newest row, so it
        # must win over the dispatch it supersedes.
        current = dispatch_by_booking.get(key)
        if current is None or str(row.get("created_at") or "") >= \
                str(current.get("created_at") or ""):
            dispatch_by_booking[key] = row
    lines: List[Dict[str, Any]] = []
    seen = set()
    for booking in bookings:
        booking_id = str(booking.get("id"))
        seen.add(booking_id)
        dispatch = dispatch_by_booking.get(booking_id) or {}
        customer = {}
        if hasattr(repo, "customer"):
            customer = repo.customer(booking.get("customer_id")) or {}
        contractor_id = dispatch.get("contractor_id") or booking.get("contractor_id")
        status = dispatch.get("status") or booking.get("status") or "incoming"
        stage = _stage(str(status), bool(contractor_id))
        lines.append({
            "booking_id": booking.get("id"),
            "job_id": dispatch.get("job_id") or booking.get("id"),
            "customer_id": booking.get("customer_id"),
            "customer_name": customer.get("full_name"),
            "service_address": customer.get("service_address"),
            "contact_phone": customer.get("phone"),
            "service": booking.get("service"),
            "rooms": booking.get("rooms"),
            "requested_at": dispatch.get("requested_at") or booking.get("requested_at"),
            "price": booking.get("price"),
            "status": status,
            "contractor_id": contractor_id,
            "contractor_name": roster.get(str(contractor_id)) if contractor_id else None,
            "stage": stage["stage"],
            "next_action": stage["next_action"],
        })
    for dispatch in dispatches:
        booking_id = str(dispatch.get("booking_id") or "")
        if booking_id in seen:
            continue
        contractor_id = dispatch.get("contractor_id")
        status = dispatch.get("status") or "incoming"
        stage = _stage(str(status), bool(contractor_id))
        lines.append({
            "booking_id": dispatch.get("booking_id"),
            "job_id": dispatch.get("job_id"),
            "customer_id": None,
            "customer_name": None,
            "service_address": dispatch.get("suburb"),
            "contact_phone": None,
            "service": dispatch.get("required_skill"),
            "rooms": None,
            "requested_at": dispatch.get("requested_at"),
            "price": None,
            "status": status,
            "contractor_id": contractor_id,
            "contractor_name": roster.get(str(contractor_id)) if contractor_id else None,
            "stage": stage["stage"],
            "next_action": stage["next_action"],
        })
    lines.sort(key=lambda row: (str(row.get("requested_at") or ""),
                                str(row.get("booking_id") or "")))
    return lines


def handle(payload: Optional[Dict[str, Any]] = None, repo: Any = None) -> Dict[str, Any]:
    data = dict(payload or {})
    booking_id = str(data.get("booking_id") or "").strip()
    if not booking_id:
        board = _board(repo)
        incoming = [row for row in board if row["stage"] == "intake"]
        upcoming = [row for row in board if row["stage"] in ("scheduled", "on_site")]
        closed = [row for row in board if row["stage"] == "closed"]
        return {"ok": True, "record": dict(data), "awaiting_input": True,
                "assigned": False, "assignment_mode": "office_assign",
                "board": board, "incoming": incoming, "upcoming": upcoming,
                "closed": closed, "board_size": len(board)}

    contractor_id = str(data.get("contractor_id") or "").strip()
    job_id = str(data.get("job_id") or booking_id)
    skill = _norm(data.get("required_skill") or data.get("service") or "carpet_cleaning")
    suburb = _norm(data.get("suburb"))

    contractors: List[Dict[str, Any]] = []
    dispatches: List[Dict[str, Any]] = []
    if repo is not None and hasattr(repo, "contractors"):
        contractors = list(repo.contractors())
        dispatches = list(repo.dispatches())

    load_by_contractor: Dict[str, int] = {}
    for row in dispatches:
        other = str(row.get("contractor_id") or "")
        if not other or other == contractor_id:
            continue
        if str(row.get("status")) in ("assigned", "incoming", "upcoming"):
            load_by_contractor[other] = load_by_contractor.get(other, 0) + 1

    candidates = [
        _candidate(person, suburb, skill, load_by_contractor.get(str(person.get("id")), 0))
        for person in contractors
    ]
    ranked = _rank(candidates)

    wanted_status = str(data.get("status") or "")
    if not contractor_id and wanted_status not in ("", "incoming", "upcoming") and ranked:
        # The office asked for an assignment without naming anyone: take the
        # best available contractor from the ranking. Incoming/upcoming rows
        # stay unassigned until the dispatcher chooses.
        available = [row for row in ranked if row["active"] and not row["at_capacity"]]
        if available:
            contractor_id = str(available[0]["contractor_id"])

    registered = execute(
        "dispatch_matching",
        {
            "job_id": job_id,
            "required_skills": [skill],
            "location": {"suburb": data.get("suburb") or ""},
            "distance_km": data.get("distance_km") or 0,
            "assigned_to": contractor_id or None,
        },
        action="register_job",
    )
    if not ok(registered):
        return {"ok": False, "error": refusal(registered), "block": "dispatch_matching"}

    assigned = bool(contractor_id)
    status = str(data.get("status") or ("assigned" if assigned else "incoming"))
    if status == "assigned" and not assigned:
        # A row cannot be reported as assigned when nobody is tied to it; it
        # stays on the board as an upcoming (or incoming) job to assign.
        status = "upcoming" if data.get("requested_at") else "incoming"
    record = {
        "booking_id": booking_id,
        "contractor_id": contractor_id or None,
        "requested_at": data.get("requested_at"),
        "suburb": data.get("suburb"),
        "status": status,
        "job_id": job_id,
        "required_skill": skill,
    }
    chosen = next((row for row in ranked if str(row["contractor_id"]) == contractor_id), None)
    stage = _stage(status, assigned)
    return {
        "ok": True,
        "record": record,
        "assigned": assigned,
        "assignment_mode": "office_assign",
        "claim_pool": "optional (claim_pool_mode_optional)",
        "dispatch": registered,
        "chosen": chosen,
        "candidates": ranked,
        "roster_size": len(contractors),
        "stage": stage["stage"],
        "next_action": stage["next_action"],
        # None when no roster is reachable: the row is still accepted, but
        # membership cannot be claimed without a roster to check it against.
        "contractor_on_roster": bool(chosen) if contractors else None,
    }
