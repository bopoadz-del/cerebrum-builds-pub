"""Inspection requests: raising, filtering, one-time decisions, take-backs and corrections."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from app.config import policy
from app.core import roles, time as clock
from app.core.auth import Principal, require_permission
from app.core.errors import conflict, forbidden, not_found, unprocessable
from app.db import repo
from app.integrations import database_adapter, governance_adapter, rbac_adapter
from app.services import corrections_service, notifications_service
from app.services.pour_stage import advance, is_locked

_RECORD = "inspection"


def _serialize(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "inspection_id": row["id"],
        "pour_id": row["pour_id"],
        "element": row["element"],
        "stage": row["stage"],
        "status": row["status"],
        "raised_by": row["raised_by"],
        "raised_at": clock.iso_datetime(row.get("raised_at")),
        "decided_by": row.get("decided_by"),
        "decided_at": clock.iso_datetime(row.get("decided_at")),
        "decision_reason": row.get("decision_reason"),
        "approval_valid": bool(row.get("approval_valid")),
        "same_person_decision": bool(row.get("same_person_decision")),
    }


def _read_in_tx(t: Any, inspection_id: str) -> dict[str, Any]:
    rows = t.read("inspections", {"id": inspection_id})
    if not rows:
        raise not_found("Inspection request not found")
    return rows[0]


def _read_pour_in_tx(t: Any, pour_id: str) -> dict[str, Any]:
    rows = t.read("pours", {"id": pour_id})
    if not rows:
        raise not_found("Pour not found")
    return rows[0]


def raise_inspection(principal: Principal, pour_id: str, element: str, stage: str) -> dict[str, Any]:
    pour = repo.resolve_record("pours", principal.customer_id, pour_id, "Pour")
    require_permission(principal, roles.INSPECTION_RAISE)
    clean_element = repo.require_text(element, "element")
    clean_stage = repo.require_text(stage, "stage")
    customer_id = principal.customer_id
    now = repo.now()
    inspection_id = repo.new_id()

    def work(t: Any) -> None:
        current_pour = _read_pour_in_tx(t, pour_id)
        if current_pour["stage"] in policy.LOCKED_POUR_STAGES:
            raise conflict(
                f"An inspection request cannot be raised on a pour that is {current_pour['stage']}"
            )
        t.insert(
            "inspections",
            {
                "id": inspection_id,
                "customer_id": customer_id,
                "pour_id": pour_id,
                "element": clean_element,
                "stage": clean_stage,
                "status": "open",
                "raised_by": principal.user_id,
                "raised_at": now,
                "approval_valid": False,
                "same_person_decision": False,
                "updated_at": now,
            },
        )
        if current_pour["stage"] == "planned":
            new_stage = advance(current_pour["stage"], "inspection_requested")
            t.update("pours", {"stage": new_stage, "updated_at": now}, {"id": pour_id})
            repo.insert_history(
                t,
                customer_id,
                "pour",
                pour_id,
                "transition",
                "stage",
                "planned",
                new_stage,
                "Inspection request raised",
                principal.user_id,
                now,
            )

    database_adapter.run_and_retry(work, customer_id)
    return {
        "inspection_id": inspection_id,
        "pour_id": pour_id,
        "element": clean_element,
        "stage": clean_stage,
        "status": "open",
        "raised_by": principal.user_id,
    }


def list_inspections(
    principal: Principal,
    *,
    pour_id: str | None = None,
    element: str | None = None,
    status: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    require_permission(principal, roles.READ)
    if status is not None:
        repo.require_choice(status, policy.INSPECTION_STATUSES, "status")
    repo.ensure_ready()
    rows = repo.customer_rows("inspections", principal.customer_id, order=["-raised_at", "-id"])
    element_part = element.strip().lower() if element else ""
    filtered = []
    for row in rows:
        if pour_id is not None and row.get("pour_id") != pour_id:
            continue
        if element_part and element_part not in str(row.get("element") or "").lower():
            continue
        if status is not None and row.get("status") != status:
            continue
        raised_day = clock.day_of(row["raised_at"]) if row.get("raised_at") else None
        if date_from is not None and raised_day is not None and raised_day < date_from:
            continue
        if date_to is not None and raised_day is not None and raised_day > date_to:
            continue
        filtered.append(row)
    total = len(filtered)
    page = filtered[offset : offset + limit] if limit else filtered[offset:]
    return {
        "inspections": [_serialize(row) for row in page],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


def get_inspection(principal: Principal, inspection_id: str) -> dict[str, Any]:
    row = repo.resolve_record("inspections", principal.customer_id, inspection_id, "Inspection request")
    require_permission(principal, roles.READ)
    history = repo.history_for(principal.customer_id, _RECORD, inspection_id)
    return {
        "inspection_id": row["id"],
        "pour_id": row["pour_id"],
        "element": row["element"],
        "stage": row["stage"],
        "status": row["status"],
        "decision_reason": row.get("decision_reason"),
        "decided_by": row.get("decided_by"),
        "decided_at": clock.iso_datetime(row.get("decided_at")),
        "raised_by": row["raised_by"],
        "approval_valid": bool(row.get("approval_valid")),
        "history": history,
    }


def decide_inspection(
    principal: Principal,
    inspection_id: str,
    decision: str,
    reason: str,
) -> dict[str, Any]:
    row = repo.resolve_record("inspections", principal.customer_id, inspection_id, "Inspection request")
    require_permission(principal, roles.INSPECTION_DECIDE)
    repo.require_choice(decision, ("passed", "refused"), "decision")
    clean_reason = repo.require_text(reason, "reason")
    if row["status"] != "open":
        raise conflict(f"This inspection request is {row['status']}; only an open request can be decided")
    customer_id = principal.customer_id
    raiser_id = row["raised_by"]
    same_person = False
    if principal.user_id == raiser_id:
        if rbac_adapter.other_eligible_decider_exists(customer_id, principal.user_id, policy.INSPECTION_DECIDER_ROLES):
            raise forbidden(
                "The person who raised an inspection request cannot decide it while another eligible decider exists"
            )
        same_person = True
    else:
        governance_adapter.decide_distinct(
            customer_id,
            "inspection_decision",
            inspection_id,
            raiser_id,
            principal.user_id,
            approved=(decision == "passed"),
            reason=clean_reason,
            details={"element": row["element"], "stage": row["stage"], "decision": decision},
        )

    now = repo.now()
    box: dict[str, Any] = {}

    def work(t: Any) -> None:
        current = _read_in_tx(t, inspection_id)
        if current["status"] != "open":
            raise conflict(f"This inspection request is {current['status']}; it has already been decided")
        pour = _read_pour_in_tx(t, current["pour_id"])
        if pour["stage"] in policy.LOCKED_POUR_STAGES:
            raise conflict(f"The pour is {pour['stage']} and its inspection requests cannot be decided")
        new_stage = pour["stage"]
        if decision == "passed" and pour["stage"] == "inspection_requested":
            new_stage = advance(pour["stage"], "inspection_passed")
            t.update("pours", {"stage": new_stage, "updated_at": now}, {"id": pour["id"]})
            repo.insert_history(
                t,
                customer_id,
                "pour",
                pour["id"],
                "transition",
                "stage",
                pour["stage"],
                new_stage,
                clean_reason,
                principal.user_id,
                now,
            )
        t.update(
            "inspections",
            {
                "status": decision,
                "decided_by": principal.user_id,
                "decided_at": now,
                "decision_reason": clean_reason,
                "approval_valid": decision == "passed",
                "same_person_decision": bool(same_person),
                "updated_at": now,
            },
            {"id": inspection_id},
        )
        repo.insert_history(
            t,
            customer_id,
            _RECORD,
            inspection_id,
            "decision",
            "status",
            "open",
            decision,
            clean_reason,
            principal.user_id,
            now,
        )
        box.update(
            {
                "inspection_id": inspection_id,
                "pour_id": current["pour_id"],
                "status": decision,
                "decision_reason": clean_reason,
                "decided_by": principal.user_id,
                "decided_at": clock.iso_datetime(now),
                "same_person_decision": bool(same_person),
                "pour_stage": new_stage,
                "pour_reference": pour["reference"],
                "raised_by": current["raised_by"],
            }
        )

    database_adapter.run_and_retry(work, customer_id)
    if decision == "refused":
        notifications_service.notify_inspection_refused(
            customer_id,
            box["pour_reference"],
            clean_reason,
            box["raised_by"],
            principal.user_id,
        )
    box.pop("pour_reference", None)
    box.pop("raised_by", None)
    return box


def take_back_inspection(principal: Principal, inspection_id: str, reason: str) -> dict[str, Any]:
    repo.resolve_record("inspections", principal.customer_id, inspection_id, "Inspection request")
    require_permission(principal, roles.INSPECTION_TAKE_BACK)
    clean_reason = repo.require_text(reason, "reason")
    customer_id = principal.customer_id
    now = repo.now()

    def work(t: Any) -> dict[str, Any]:
        current = _read_in_tx(t, inspection_id)
        if current["status"] != "passed" or not bool(current.get("approval_valid")):
            raise conflict("Only a passed inspection decision that still stands can be taken back")
        t.update(
            "inspections",
            {
                "status": "open",
                "approval_valid": False,
                "same_person_decision": False,
                "updated_at": now,
            },
            {"id": inspection_id},
        )
        repo.insert_history(
            t,
            customer_id,
            _RECORD,
            inspection_id,
            "take_back",
            "status",
            "passed",
            "open",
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
        inspection_id,
        "approval_take_back",
        "passed",
        "open",
        clean_reason,
    )
    return {
        "inspection_id": inspection_id,
        "pour_id": current["pour_id"],
        "status": "open",
        "approval_valid": False,
        "reason": clean_reason,
        "taken_back_by": principal.user_id,
        "taken_back_at": clock.iso_datetime(now),
    }


def correct_inspection(
    principal: Principal,
    inspection_id: str,
    field: str,
    new_value: str,
    reason: str,
) -> dict[str, Any]:
    row = repo.resolve_record("inspections", principal.customer_id, inspection_id, "Inspection request")
    corrections_service.require_whitelisted(_RECORD, field)
    clean_reason = repo.require_text(reason, "reason")
    pour = repo.resolve_record("pours", principal.customer_id, row["pour_id"], "Pour")
    locked_now = is_locked(pour)
    corrections_service.authorize(
        principal,
        _RECORD,
        entered_by=row.get("raised_by"),
        locked=locked_now,
    )
    parsed = corrections_service.text_value(new_value)
    customer_id = principal.customer_id
    now = repo.now()
    box: dict[str, Any] = {}

    def work(t: Any) -> None:
        current = _read_in_tx(t, inspection_id)
        current_pour = _read_pour_in_tx(t, current["pour_id"])
        locked = is_locked(current_pour)
        corrections_service.authorize(principal, _RECORD, entered_by=current.get("raised_by"), locked=locked)
        old_value = current.get(field)
        corrections_service.require_change(old_value, parsed)
        t.update("inspections", {field: parsed, "updated_at": now}, {"id": inspection_id})
        entry_id = corrections_service.write_history(
            t,
            customer_id,
            _RECORD,
            inspection_id,
            field,
            old_value,
            parsed,
            clean_reason,
            principal,
            now,
        )
        approval_invalidated = False
        if current["status"] in ("passed", "refused") or bool(current.get("approval_valid")):
            t.update(
                "inspections",
                {"status": "open", "approval_valid": False, "same_person_decision": False, "updated_at": now},
                {"id": inspection_id},
            )
            repo.insert_history(
                t,
                customer_id,
                _RECORD,
                inspection_id,
                "approval_invalidated",
                "status",
                current["status"],
                "open",
                clean_reason,
                principal.user_id,
                now,
            )
            approval_invalidated = True
        box.update(
            {
                "correction_id": entry_id,
                "inspection_id": inspection_id,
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
            inspection_id,
            field,
            box["old_value"],
            box["new_value"],
            clean_reason,
        )
    box.pop("_locked", None)
    return box
