"""Formwork removal requests: raising, one-time decisions, take-backs, completion and corrections."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from app.config import policy
from app.core import roles, time as clock
from app.core.auth import Principal, require_permission
from app.core.errors import conflict, forbidden, not_found, unprocessable
from app.db import repo
from app.integrations import database_adapter, governance_adapter, rbac_adapter
from app.services import corrections_service, notifications_service

_RECORD = "removal"
_ACTION = "removal_decision"


def _serialize(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "removal_id": row["id"],
        "pour_id": row["pour_id"],
        "element": row["element"],
        "status": row["status"],
        "reason": row["reason"],
        "decision_reason": row.get("decision_reason"),
        "requested_by": row["requested_by"],
        "requested_at": clock.iso_datetime(row.get("requested_at")),
        "decided_by": row.get("decided_by"),
        "decided_at": clock.iso_datetime(row.get("decided_at")),
        "removed_at": clock.iso_datetime(row.get("removed_at")),
        "removed_by": row.get("removed_by"),
        "approval_valid": bool(row.get("approval_valid")),
        "same_person_decision": bool(row.get("same_person_decision")),
    }


def _read_removal_in_tx(t: Any, removal_id: str) -> dict[str, Any]:
    rows = t.read("removal_requests", {"id": removal_id})
    if not rows:
        raise not_found("Removal request not found")
    return rows[0]


def _read_pour_in_tx(t: Any, pour_id: str) -> dict[str, Any]:
    rows = t.read("pours", {"id": pour_id})
    if not rows:
        raise not_found("Pour not found")
    return rows[0]


def raise_removal(principal: Principal, pour_id: str, element: str, reason: str) -> dict[str, Any]:
    repo.resolve_record("pours", principal.customer_id, pour_id, "Pour")
    require_permission(principal, roles.REMOVAL_RAISE)
    clean_element = repo.require_text(element, "element")
    clean_reason = repo.require_text(reason, "reason")
    customer_id = principal.customer_id
    now = repo.now()
    removal_id = repo.new_id()
    box: dict[str, Any] = {}

    def work(t: Any) -> None:
        pour = _read_pour_in_tx(t, pour_id)
        if pour["stage"] not in policy.PLACED_STAGES:
            raise conflict(
                f"A removal request can be raised only after the pour's concrete is placed; the pour is {pour['stage']}"
            )
        existing = t.read("removal_requests", {"pour_id": pour_id, "element": clean_element})
        if any(row.get("status") in ("approved", "done") for row in existing):
            raise conflict(
                "An approved or completed removal request already exists for this element of this pour"
            )
        t.insert(
            "removal_requests",
            {
                "id": removal_id,
                "customer_id": customer_id,
                "pour_id": pour_id,
                "element": clean_element,
                "reason": clean_reason,
                "status": "pending",
                "requested_by": principal.user_id,
                "requested_at": now,
                "approval_valid": False,
                "same_person_decision": False,
                "updated_at": now,
            },
        )
        box["pour_reference"] = pour["reference"]

    database_adapter.run_and_retry(work, customer_id)
    notifications_service.notify_removal_waiting(
        customer_id,
        box["pour_reference"],
        clean_element,
        principal.user_id,
    )
    return {
        "removal_id": removal_id,
        "pour_id": pour_id,
        "element": clean_element,
        "status": "pending",
        "reason": clean_reason,
        "requested_by": principal.user_id,
    }


def list_removals(principal: Principal, pour_id: str) -> dict[str, Any]:
    repo.resolve_record("pours", principal.customer_id, pour_id, "Pour")
    require_permission(principal, roles.READ)
    rows = [row for row in repo.customer_rows("removal_requests", principal.customer_id) if row.get("pour_id") == pour_id]
    rows.sort(key=lambda row: (row.get("requested_at"), row.get("id")))
    return {"removals": [_serialize(row) for row in rows], "total": len(rows)}


def get_removal(principal: Principal, removal_id: str) -> dict[str, Any]:
    row = repo.resolve_record("removal_requests", principal.customer_id, removal_id, "Removal request")
    require_permission(principal, roles.READ)
    history = repo.history_for(principal.customer_id, _RECORD, removal_id)
    return {
        "removal_id": row["id"],
        "pour_id": row["pour_id"],
        "element": row["element"],
        "status": row["status"],
        "reason": row["reason"],
        "decision_reason": row.get("decision_reason"),
        "requested_by": row["requested_by"],
        "decided_by": row.get("decided_by"),
        "decided_at": clock.iso_datetime(row.get("decided_at")),
        "removed_at": clock.iso_datetime(row.get("removed_at")),
        "approval_valid": bool(row.get("approval_valid")),
        "history": history,
    }


def decide_removal(
    principal: Principal,
    removal_id: str,
    decision: str,
    reason: str,
    element: str,
) -> dict[str, Any]:
    row = repo.resolve_record("removal_requests", principal.customer_id, removal_id, "Removal request")
    require_permission(principal, roles.REMOVAL_DECIDE)
    repo.require_choice(decision, ("approved", "refused"), "decision")
    clean_reason = repo.require_text(reason, "reason")
    clean_element = repo.require_text(element, "element")
    if row["status"] != "pending":
        raise conflict(f"This removal request is {row['status']}; only a pending request can be decided")
    if clean_element != row["element"]:
        raise unprocessable("element does not match the element of this removal request", field="element")
    pour = repo.resolve_record("pours", principal.customer_id, row["pour_id"], "Pour")
    if pour["stage"] in policy.LOCKED_POUR_STAGES:
        raise conflict(f"The pour is {pour['stage']} and its removal requests cannot be decided")

    customer_id = principal.customer_id
    requester_id = row["requested_by"]
    same_person = False
    if principal.user_id == requester_id:
        if rbac_adapter.other_eligible_decider_exists(customer_id, principal.user_id, policy.REMOVAL_APPROVER_ROLES):
            raise forbidden(
                "The requester cannot decide their own removal request while another eligible approver exists"
            )
        same_person = True
    else:
        governance_adapter.decide_distinct(
            customer_id,
            _ACTION,
            removal_id,
            requester_id,
            principal.user_id,
            approved=(decision == "approved"),
            reason=clean_reason,
            details={"element": clean_element, "decision": decision},
        )

    now = repo.now()
    box: dict[str, Any] = {}

    def work(t: Any) -> None:
        current = _read_removal_in_tx(t, removal_id)
        if current["status"] != "pending":
            raise conflict(f"This removal request is {current['status']}; it has already been decided")
        current_pour = _read_pour_in_tx(t, current["pour_id"])
        if current_pour["stage"] in policy.LOCKED_POUR_STAGES:
            raise conflict(f"The pour is {current_pour['stage']} and its removal requests cannot be decided")
        if clean_element != current["element"]:
            raise unprocessable("element does not match the element of this removal request", field="element")
        t.update(
            "removal_requests",
            {
                "status": decision,
                "decided_by": principal.user_id,
                "decided_at": now,
                "decision_reason": clean_reason,
                "approval_valid": decision == "approved",
                "same_person_decision": bool(same_person),
                "updated_at": now,
            },
            {"id": removal_id},
        )
        repo.insert_history(
            t,
            customer_id,
            _RECORD,
            removal_id,
            "decision",
            "status",
            "pending",
            decision,
            clean_reason,
            principal.user_id,
            now,
        )
        box.update(
            {
                "removal_id": removal_id,
                "pour_id": current["pour_id"],
                "element": current["element"],
                "status": decision,
                "decision_reason": clean_reason,
                "decided_by": principal.user_id,
                "decided_at": clock.iso_datetime(now),
                "same_person_decision": bool(same_person),
            }
        )

    database_adapter.run_and_retry(work, customer_id)
    return box


def take_back_removal(principal: Principal, removal_id: str, reason: str) -> dict[str, Any]:
    repo.resolve_record("removal_requests", principal.customer_id, removal_id, "Removal request")
    require_permission(principal, roles.REMOVAL_TAKE_BACK)
    clean_reason = repo.require_text(reason, "reason")
    customer_id = principal.customer_id
    now = repo.now()

    def work(t: Any) -> dict[str, Any]:
        current = _read_removal_in_tx(t, removal_id)
        if current.get("removed_at") is not None or current["status"] == "done":
            raise conflict("A removal that has already been recorded as done cannot be taken back")
        if current["status"] != "approved" or not bool(current.get("approval_valid")):
            raise conflict("Only an approved removal decision that still stands can be taken back")
        t.update(
            "removal_requests",
            {
                "status": "pending",
                "approval_valid": False,
                "same_person_decision": False,
                "updated_at": now,
            },
            {"id": removal_id},
        )
        repo.insert_history(
            t,
            customer_id,
            _RECORD,
            removal_id,
            "take_back",
            "status",
            "approved",
            "pending",
            clean_reason,
            principal.user_id,
            now,
        )
        return current

    current = database_adapter.run_and_retry(work, customer_id)
    corrections_service.audit_take_back(
        customer_id,
        principal,
        _RECORD,
        removal_id,
        "approval_take_back",
        "approved",
        "pending",
        clean_reason,
    )
    return {
        "removal_id": removal_id,
        "pour_id": current["pour_id"],
        "status": "pending",
        "approval_valid": False,
        "reason": clean_reason,
        "taken_back_by": principal.user_id,
        "taken_back_at": clock.iso_datetime(now),
    }


def complete_removal(principal: Principal, removal_id: str, removed_at: datetime) -> dict[str, Any]:
    repo.resolve_record("removal_requests", principal.customer_id, removal_id, "Removal request")
    require_permission(principal, roles.REMOVAL_COMPLETE)
    when = clock.parse_datetime(removed_at, field="removed_at")
    if clock.is_future_datetime(when):
        raise unprocessable("removed_at cannot be in the future", field="removed_at")
    customer_id = principal.customer_id
    now = repo.now()
    box: dict[str, Any] = {}

    def work(t: Any) -> None:
        current = _read_removal_in_tx(t, removal_id)
        if current.get("removed_at") is not None or current["status"] == "done":
            raise conflict("This removal request has already been recorded as done")
        if current["status"] != "approved" or not bool(current.get("approval_valid")):
            raise conflict("Formwork can be stripped only after a removal request for this pour and element is approved and still valid")
        pour = _read_pour_in_tx(t, current["pour_id"])
        if pour["stage"] in policy.LOCKED_POUR_STAGES:
            raise conflict(f"The pour is {pour['stage']} and formwork cannot be removed")
        if pour["stage"] != "curing":
            raise conflict(
                f"Formwork can be removed only after curing; the pour is {pour['stage']}"
            )
        placed_at = pour.get("placed_at")
        if placed_at is not None and when < placed_at:
            raise unprocessable(
                "removed_at cannot be before the recorded concrete placement time",
                field="removed_at",
            )
        others = t.read("removal_requests", {"pour_id": current["pour_id"], "element": current["element"]})
        if any(row["id"] != removal_id and row.get("status") == "done" for row in others):
            raise conflict("The formwork of this element of this pour has already been removed once")
        t.update(
            "removal_requests",
            {
                "status": "done",
                "removed_at": when,
                "removed_by": principal.user_id,
                "updated_at": now,
            },
            {"id": removal_id},
        )
        repo.insert_history(
            t,
            customer_id,
            _RECORD,
            removal_id,
            "complete",
            "status",
            "approved",
            "done",
            "Formwork removal recorded",
            principal.user_id,
            now,
        )
        t.update(
            "pours",
            {"stage": "formwork_removed", "updated_at": now},
            {"id": current["pour_id"]},
        )
        repo.insert_history(
            t,
            customer_id,
            "pour",
            current["pour_id"],
            "transition",
            "stage",
            "curing",
            "formwork_removed",
            "Formwork removal recorded",
            principal.user_id,
            now,
        )
        box.update(
            {
                "removal_id": removal_id,
                "pour_id": current["pour_id"],
                "status": "done",
                "removed_at": clock.iso_datetime(when),
                "pour_stage": "formwork_removed",
            }
        )

    database_adapter.run_and_retry(work, customer_id)
    return box


def correct_removal(
    principal: Principal,
    removal_id: str,
    field: str,
    new_value: str,
    reason: str,
) -> dict[str, Any]:
    row = repo.resolve_record("removal_requests", principal.customer_id, removal_id, "Removal request")
    corrections_service.require_whitelisted(_RECORD, field)
    clean_reason = repo.require_text(reason, "reason")
    pour = repo.resolve_record("pours", principal.customer_id, row["pour_id"], "Pour")
    locked_now = pour["stage"] == "closed"
    corrections_service.authorize(principal, _RECORD, entered_by=row.get("requested_by"), locked=locked_now)
    parsed = corrections_service.text_value(new_value)
    customer_id = principal.customer_id
    now = repo.now()
    box: dict[str, Any] = {}

    def work(t: Any) -> None:
        current = _read_removal_in_tx(t, removal_id)
        current_pour = _read_pour_in_tx(t, current["pour_id"])
        if current_pour["stage"] == "called_off":
            raise conflict("The pour is called off and takes no removal request correction")
        if current_pour["stage"] not in (*policy.PLACED_STAGES, "closed"):
            raise conflict(
                f"The pour is {current_pour['stage']}; a removal request can be corrected only while its concrete is placed or the pour is closed"
            )
        locked = current_pour["stage"] == "closed"
        corrections_service.authorize(
            principal,
            _RECORD,
            entered_by=current.get("requested_by"),
            locked=locked,
        )
        old_value = current.get("reason")
        corrections_service.require_change(old_value, parsed)
        t.update("removal_requests", {"reason": parsed, "updated_at": now}, {"id": removal_id})
        entry_id = corrections_service.write_history(
            t,
            customer_id,
            _RECORD,
            removal_id,
            field,
            old_value,
            parsed,
            clean_reason,
            principal,
            now,
        )
        approval_invalidated = False
        if current["status"] == "approved" or bool(current.get("approval_valid")):
            t.update(
                "removal_requests",
                {"status": "pending", "approval_valid": False, "same_person_decision": False, "updated_at": now},
                {"id": removal_id},
            )
            repo.insert_history(
                t,
                customer_id,
                _RECORD,
                removal_id,
                "approval_invalidated",
                "status",
                "approved",
                "pending",
                clean_reason,
                principal.user_id,
                now,
            )
            approval_invalidated = True
        box.update(
            {
                "correction_id": entry_id,
                "removal_id": removal_id,
                "field": field,
                "old_value": repo.as_text(old_value),
                "new_value": repo.as_text(parsed),
                "reason": clean_reason,
                "changed_by": principal.user_id,
                "changed_at": clock.iso_datetime(now),
                "approval_invalidated": approval_invalidated,
                "_locked": locked,
            }
        )

    database_adapter.run_and_retry(work, customer_id)
    if box.get("_locked"):
        corrections_service.audit_locked(
            customer_id,
            principal,
            _RECORD,
            removal_id,
            field,
            box["old_value"],
            box["new_value"],
            clean_reason,
        )
    box.pop("_locked", None)
    return box
