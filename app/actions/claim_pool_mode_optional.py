"""Claim/pool mode -- the clearly marked OPTION beside office assignment.

The office-assign path is the default (see office_dispatch_view). This
capability ships the optional pool: a booking is offered and a contractor
accepts it. It is off unless mode="claim_pool".

SCOPE
  READS  the request payload
  WRITES the response only (the route persists it for the caller's tenant)
  NEVER  an offer for a booking that does not exist, an amount below zero
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from app.dispatch import execute, ok, refusal
from app.references import reference

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "claim_pool_mode_optional"
ENTITY = "claim_pool_mode_optional"
BLOCK_IDS = ["offer_bidding"]

MODES = ["office_assign", "claim_pool"]
OPERATIONS = ["offer", "accept"]


def _pool(repo: Any) -> List[Dict[str, Any]]:
    """The contractor pool an offer can be shown to, when a roster exists."""
    if repo is None or not hasattr(repo, "contractors"):
        return []
    pool = []
    for person in repo.contractors():
        pool.append({
            "contractor_id": person.get("id"),
            "full_name": person.get("full_name"),
            "service_area": person.get("service_area"),
            "active": person.get("active") in (True, 1, "1", "true", "True"),
        })
    return pool


def _offers(repo: Any, booking_id: str) -> List[Dict[str, Any]]:
    if repo is None or not hasattr(repo, "claim_offers"):
        return []
    try:
        return list(repo.claim_offers(booking_id))
    except Exception:
        return []


def handle(payload: Optional[Dict[str, Any]] = None, repo: Any = None) -> Dict[str, Any]:
    data = dict(payload or {})
    booking_id = str(data.get("booking_id") or "").strip()
    if not booking_id:
        return {"ok": True, "record": dict(data), "awaiting_input": True,
                "claim_path_enabled": False, "pool": _pool(repo)}
    mode = str(data.get("mode") or "office_assign")
    if mode not in MODES:
        return {"ok": False, "error": "mode must be one of: %s" % ", ".join(MODES)}
    operation = str(data.get("operation") or "offer")
    if operation not in OPERATIONS:
        return {"ok": False,
                "error": "operation must be one of: %s" % ", ".join(OPERATIONS)}
    try:
        amount = float(data.get("offer_amount") or 0)
    except (TypeError, ValueError):
        return {"ok": False, "error": "offer_amount must be a number"}
    if amount < 0:
        return {"ok": False, "error": "offer_amount must be >= 0"}
    if operation == "offer" and mode == "claim_pool" and amount <= 0:
        # A pool offer with no money on it is not an offer, and the bidding
        # block would refuse it: fail closed instead of recording a figure
        # nobody supplied.
        return {"ok": False,
                "error": "a claim_pool offer needs an offer_amount greater than zero"}

    if operation == "accept":
        if mode != "claim_pool":
            return {"ok": False,
                    "error": "accepting is only available in claim_pool mode"}
        contractor_id = str(data.get("contractor_id") or "").strip()
        if not contractor_id:
            return {"ok": False,
                    "error": "contractor_id is required to accept a pool booking"}
        offers = _offers(repo, booking_id)
        accepted = [row for row in offers if str(row.get("status")) == "accepted"]
        if accepted:
            return {"ok": False,
                    "error": "booking already accepted by %s" % accepted[0].get("contractor_id"),
                    "accepted_by": accepted[0].get("contractor_id")}
        if repo is not None and not any(
            str(row.get("status")) == "offered" and
            str(row.get("mode") or "claim_pool") == "claim_pool" for row in offers
        ):
            return {"ok": False,
                    "error": "no open pool offer for booking %s" % booking_id}
        ranking = execute("offer_bidding", {"task_id": booking_id}, action="rank")
        if not ok(ranking):
            return {"ok": False, "error": refusal(ranking), "block": "offer_bidding"}
        record = {
            "booking_id": booking_id,
            "contractor_id": contractor_id,
            "offer_amount": amount,
            "mode": "claim_pool",
            "status": "accepted",
            "operation": "accept",
        }
        return {"ok": True, "record": record, "claim_path_enabled": True,
                "accepted": True, "claimed_by": contractor_id,
                "offer_ref": reference(booking_id, contractor_id, amount, "accept",
                                       prefix="offer"),
                "ranking": ranking.get("ranked") or [],
                "pool": _pool(repo)}

    placed = None
    if amount > 0:
        placed = execute(
            "offer_bidding",
            {
                "task_id": booking_id,
                "provider_id": str(data.get("contractor_id") or "pool"),
                "amount": amount,
            },
            action="place",
        )
        if not ok(placed):
            return {"ok": False, "error": refusal(placed), "block": "offer_bidding"}
    record = {
        "booking_id": booking_id,
        "contractor_id": data.get("contractor_id"),
        "offer_amount": amount,
        "mode": mode,
        "status": "offered" if mode == "claim_pool" else "office_assigned",
        "operation": "offer",
    }
    return {"ok": True, "record": record, "claim_path_enabled": mode == "claim_pool",
            "offer_ref": reference(booking_id, data.get("contractor_id"), amount, mode,
                                   prefix="offer"),
            "offer": placed,
            "pool": _pool(repo)}
