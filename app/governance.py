"""Adapter to governance_gate for striking and exceedance approvals, with the product's role and sole-practitioner rules."""
from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any, Optional

from factory_stamped.store_blocks import run

from .clock import now_utc, parse_iso
from .errors import AppError, conflict, forbidden, not_found, unprocessable
from .store import store

STRIKING_ACTION = "striking_special_approval"
EXCEEDANCE_ACTION = "temperature_exceedance"


def _block(action: str, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return run("governance_gate", input={**payload, "action": action})
    except Exception as exc:
        raise AppError(409, f"the approval gate refused: {exc}") from exc


def create_request(customer_id: str, project_id: str, pour_id: str, action_type: str, requester_id: str,
                   reason: str, expires_in_hours: float, deciding_role: str) -> dict[str, Any]:
    if not isinstance(reason, str) or not reason.strip():
        raise unprocessable("reason is required", "reason")
    now = now_utc()
    expires_at = (now + timedelta(hours=float(expires_in_hours))).isoformat()
    req_id = "appreq_" + uuid.uuid4().hex
    row = {
        "id": req_id, "customer_id": customer_id, "project_id": project_id, "pour_id": pour_id,
        "action_type": action_type, "target_id": req_id, "requester_id": requester_id,
        "reason": reason.strip(), "expires_in_hours": str(expires_in_hours), "expires_at": expires_at,
        "status": "pending", "deciding_role": deciding_role, "reference": None, "note": None,
        "decided_by": None, "decided_at": None, "same_person": False, "created_at": now.isoformat(),
    }
    store().insert("approval_requests", row)
    _block("create_request", {
        "tenant_id": customer_id, "action_type": action_type, "target_id": req_id,
        "requester_id": requester_id, "expires_in_seconds": float(expires_in_hours) * 3600.0,
        "required_approvers": 1, "single_use": False,
    })
    return row


def decide_request(customer_id: str, approval_request_id: str, decision: str, decider_id: str,
                   reference: str, note: Optional[str], same_person: bool) -> dict[str, Any]:
    st = store()
    req = st.get("approval_requests", approval_request_id)
    if not req or req.get("customer_id") != customer_id:
        raise not_found("approval request")
    if req.get("status") != "pending":
        raise conflict(f"the approval request is {req.get('status')}; only a pending one can be decided")
    if req.get("expires_at"):
        try:
            if parse_iso(req["expires_at"], "expires_at") <= now_utc():
                st.update("approval_requests", {"status": "expired"}, {"id": req["id"]})
                raise conflict("the approval request has expired")
        except AppError:
            raise
        except Exception:
            pass
    now = now_utc().isoformat()
    approval_id = "appr_" + uuid.uuid4().hex
    status = "active" if decision == "APPROVED" else "rejected"
    if not same_person:
        if decision == "APPROVED":
            _block("approve", {"tenant_id": customer_id, "action_type": req["action_type"],
                               "target_id": req["target_id"], "approver_id": decider_id})
        else:
            _block("reject", {"tenant_id": customer_id, "action_type": req["action_type"],
                              "target_id": req["target_id"], "approver_id": decider_id, "reason": note or reference})
    approval = {
        "id": approval_id, "customer_id": customer_id, "project_id": req.get("project_id"),
        "approval_request_id": req["id"], "pour_id": req.get("pour_id"), "action_type": req["action_type"],
        "status": status, "reference": reference.strip(), "note": note, "approved_by": decider_id,
        "approved_at": now, "same_person": bool(same_person), "withdrawn_by": None, "withdrawn_at": None,
        "withdraw_reason": None, "expires_at": req.get("expires_at"), "reopened_for_approval": False,
        "created_at": now,
    }
    with st.transaction() as t:
        t.insert("approvals", approval)
        t.update("approval_requests", {"status": "approved" if decision == "APPROVED" else "rejected",
                                       "reference": reference.strip(), "note": note, "decided_by": decider_id,
                                       "decided_at": now, "same_person": bool(same_person)}, {"id": req["id"]})
    return approval


def active_approval(customer_id: str, project_id: str, pour_id: str, action_type: str = STRIKING_ACTION) -> Optional[dict[str, Any]]:
    st = store()
    rows = st.read("approvals", {"customer_id": customer_id, "project_id": project_id, "pour_id": pour_id,
                                 "action_type": action_type, "status": "active"}, order="created_at")
    now = now_utc()
    for row in reversed(rows):
        if not row.get("reference"):
            continue
        if row.get("expires_at"):
            try:
                if parse_iso(row["expires_at"], "expires_at") <= now:
                    st.update("approvals", {"status": "expired"}, {"id": row["id"]})
                    continue
            except Exception:
                pass
        return row
    return None


def withdraw(approval_id: str, customer_id: str, actor_id: str, reason: str) -> dict[str, Any]:
    st = store()
    row = st.get("approvals", approval_id)
    if not row or row.get("customer_id") != customer_id:
        raise not_found("approval")
    if row.get("status") != "active":
        raise conflict(f"the approval is {row.get('status')}; only an active approval can be withdrawn")
    now = now_utc().isoformat()
    with st.transaction() as t:
        t.update("approvals", {"status": "withdrawn", "withdrawn_by": actor_id, "withdrawn_at": now,
                               "withdraw_reason": reason.strip()}, {"id": approval_id})
        req = t.get("approval_requests", row.get("approval_request_id"))
        if req and req.get("status") == "approved":
            t.update("approval_requests", {"status": "withdrawn"}, {"id": req["id"]})
    return {"approval_id": approval_id, "status": "withdrawn", "withdrawn_at": now, "reason": reason.strip()}
