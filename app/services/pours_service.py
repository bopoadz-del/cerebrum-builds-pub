"""Pour register: creation, stage moves, call-off, closure, childless deletion and corrections."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from app.config import policy
from app.core import roles, time as clock
from app.core.auth import Principal, require_permission
from app.core.errors import conflict, forbidden, not_found, unprocessable
from app.db import repo
from app.integrations import database_adapter
from app.services import corrections_service
from app.services.pour_stage import advance, allowed_next, is_locked, require_stage

_RECORD = "pour"


def _serialize_summary(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "pour_id": row["id"],
        "reference": row["reference"],
        "element": row["element"],
        "location": row["location"],
        "mix": row["mix"],
        "planned_date": clock.iso_date(row["planned_date"]),
        "stage": row["stage"],
        "created_by": row["created_by"],
        "placed_at": clock.iso_datetime(row.get("placed_at")),
        "curing_started_at": clock.iso_datetime(row.get("curing_started_at")),
        "called_off_reason": row.get("called_off_reason"),
        "called_off_by": row.get("called_off_by"),
        "called_off_at": clock.iso_datetime(row.get("called_off_at")),
        "closed_at": clock.iso_datetime(row.get("closed_at")),
        "closed_by": row.get("closed_by"),
        "created_at": clock.iso_datetime(row.get("created_at")),
        "updated_at": clock.iso_datetime(row.get("updated_at")),
    }


def _serialize_read(row: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "pour_id": row["id"],
        "reference": row["reference"],
        "element": row["element"],
        "location": row["location"],
        "mix": row["mix"],
        "planned_date": clock.iso_date(row["planned_date"]),
        "stage": row["stage"],
        "placed_at": clock.iso_datetime(row.get("placed_at")),
        "called_off_reason": row.get("called_off_reason"),
        "closed_at": clock.iso_datetime(row.get("closed_at")),
        "created_by": row["created_by"],
        "history": history,
    }


def _transition_history(
    t: Any,
    customer_id: str,
    principal: Principal,
    pour_id: str,
    old_stage: str,
    new_stage: str,
    reason: str,
    when: datetime,
) -> None:
    repo.insert_history(
        t,
        customer_id,
        _RECORD,
        pour_id,
        "transition",
        "stage",
        old_stage,
        new_stage,
        reason,
        principal.user_id,
        when,
    )


def create_pour(
    principal: Principal,
    reference: str,
    element: str,
    location: str,
    mix: str,
    planned_date: date,
) -> dict[str, Any]:
    require_permission(principal, roles.POUR_CREATE)
    ref = repo.require_text(reference, "reference")
    elem = repo.require_text(element, "element")
    loc = repo.require_text(location, "location")
    mix_text = repo.require_text(mix, "mix")
    planned = clock.parse_date(planned_date, field="planned_date")
    repo.ensure_ready()
    pour_id = repo.new_id()
    now = repo.now()
    customer_id = principal.customer_id

    def work(t: Any) -> None:
        if t.read("pours", {"reference": ref}):
            raise unprocessable("reference is already used by another pour of this customer", field="reference")
        repo.insert_catching_unique(
            t,
            "pours",
            {
                "id": pour_id,
                "customer_id": customer_id,
                "reference": ref,
                "element": elem,
                "location": loc,
                "mix": mix_text,
                "planned_date": planned,
                "stage": "planned",
                "created_by": principal.user_id,
                "created_at": now,
                "updated_at": now,
            },
            field="reference",
            message="reference is already used by another pour of this customer",
        )

    database_adapter.run_and_retry(work, customer_id)
    return {
        "pour_id": pour_id,
        "reference": ref,
        "element": elem,
        "location": loc,
        "mix": mix_text,
        "planned_date": clock.iso_date(planned),
        "stage": "planned",
        "created_by": principal.user_id,
    }


def list_pours(
    principal: Principal,
    *,
    reference: str | None = None,
    element: str | None = None,
    state: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    require_permission(principal, roles.READ)
    if state is not None:
        repo.require_choice(state, policy.POUR_STAGES, "state")
    repo.ensure_ready()
    rows = repo.customer_rows("pours", principal.customer_id, order=["-created_at", "-id"])
    reference_part = reference.strip().lower() if reference else ""
    element_part = element.strip().lower() if element else ""
    filtered = []
    for row in rows:
        if reference_part and reference_part not in str(row.get("reference") or "").lower():
            continue
        if element_part and element_part not in str(row.get("element") or "").lower():
            continue
        if state is not None and row.get("stage") != state:
            continue
        planned = row.get("planned_date")
        if date_from is not None and planned is not None and planned < date_from:
            continue
        if date_to is not None and planned is not None and planned > date_to:
            continue
        filtered.append(row)
    total = len(filtered)
    page = filtered[offset : offset + limit] if limit else filtered[offset:]
    return {
        "pours": [_serialize_summary(row) for row in page],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


def get_pour(principal: Principal, pour_id: str) -> dict[str, Any]:
    row = repo.resolve_record("pours", principal.customer_id, pour_id, "Pour")
    require_permission(principal, roles.READ)
    history = repo.history_for(principal.customer_id, _RECORD, pour_id)
    return _serialize_read(row, history)


def _read_pour_in_tx(t: Any, pour_id: str) -> dict[str, Any]:
    rows = t.read("pours", {"id": pour_id})
    if not rows:
        raise not_found("Pour not found")
    return rows[0]


def place_concrete(principal: Principal, pour_id: str, placed_at: datetime) -> dict[str, Any]:
    repo.resolve_record("pours", principal.customer_id, pour_id, "Pour")
    require_permission(principal, roles.POUR_MOVE)
    when = clock.parse_datetime(placed_at, field="placed_at")
    if clock.is_future_datetime(when):
        raise unprocessable("placed_at cannot be in the future", field="placed_at")
    customer_id = principal.customer_id
    now = repo.now()

    def work(t: Any) -> str:
        pour = _read_pour_in_tx(t, pour_id)
        if pour.get("placed_at") is not None:
            raise conflict("Concrete has already been recorded as placed for this pour; a change of the placement is a correction")
        if pour["stage"] in policy.LOCKED_POUR_STAGES:
            raise conflict(f"The pour is {pour['stage']} and takes no placement")
        if pour.get("planned_date") is None or not pour.get("element") or not pour.get("location") or not pour.get("mix"):
            raise conflict("The pour must have its date, element, location and mix recorded before placement")
        inspections = t.read("inspections", {"pour_id": pour_id})
        valid_pass = any(
            row.get("status") == "passed" and bool(row.get("approval_valid"))
            for row in inspections
        )
        if not valid_pass:
            raise conflict("Concrete cannot be placed until an inspection request on this pour is passed and still valid")
        new_stage = advance(pour["stage"], "placed")
        t.update(
            "pours",
            {
                "stage": new_stage,
                "placed_at": when,
                "placed_by": principal.user_id,
                "updated_at": now,
            },
            {"id": pour_id},
        )
        _transition_history(t, customer_id, principal, pour_id, pour["stage"], new_stage, "Concrete placement recorded", now)
        return new_stage

    stage = database_adapter.run_and_retry(work, customer_id)
    return {
        "pour_id": pour_id,
        "stage": stage,
        "placed_at": clock.iso_datetime(when),
        "recorded_by": principal.user_id,
    }


def start_curing(principal: Principal, pour_id: str) -> dict[str, Any]:
    repo.resolve_record("pours", principal.customer_id, pour_id, "Pour")
    require_permission(principal, roles.POUR_MOVE)
    customer_id = principal.customer_id
    now = repo.now()

    def work(t: Any) -> None:
        pour = _read_pour_in_tx(t, pour_id)
        new_stage = advance(pour["stage"], "curing")
        t.update(
            "pours",
            {"stage": new_stage, "curing_started_at": now, "updated_at": now},
            {"id": pour_id},
        )
        _transition_history(t, customer_id, principal, pour_id, pour["stage"], new_stage, "Curing started", now)

    database_adapter.run_and_retry(work, customer_id)
    return {
        "pour_id": pour_id,
        "stage": "curing",
        "curing_started_at": clock.iso_datetime(now),
    }


def call_off(principal: Principal, pour_id: str, reason: str) -> dict[str, Any]:
    repo.resolve_record("pours", principal.customer_id, pour_id, "Pour")
    require_permission(principal, roles.POUR_CALL_OFF)
    clean_reason = repo.require_text(reason, "reason")
    customer_id = principal.customer_id
    now = repo.now()

    def work(t: Any) -> str:
        pour = _read_pour_in_tx(t, pour_id)
        if pour["stage"] not in policy.PRE_PLACEMENT_STAGES:
            raise conflict(
                f"The pour is {pour['stage']} and cannot be called off; a pour can be called off only before concrete is placed"
            )
        new_stage = advance(pour["stage"], "called_off")
        t.update(
            "pours",
            {
                "stage": new_stage,
                "called_off_reason": clean_reason,
                "called_off_by": principal.user_id,
                "called_off_at": now,
                "updated_at": now,
            },
            {"id": pour_id},
        )
        _transition_history(t, customer_id, principal, pour_id, pour["stage"], new_stage, clean_reason, now)
        inspections = t.read("inspections", {"pour_id": pour_id, "status": "open"})
        for inspection in inspections:
            t.update(
                "inspections",
                {
                    "status": "not_required",
                    "decision_reason": clean_reason,
                    "decided_by": principal.user_id,
                    "decided_at": now,
                    "approval_valid": False,
                    "updated_at": now,
                },
                {"id": inspection["id"]},
            )
            repo.insert_history(
                t,
                customer_id,
                "inspection",
                inspection["id"],
                "not_required",
                "status",
                "open",
                "not_required",
                clean_reason,
                principal.user_id,
                now,
            )
        return new_stage

    database_adapter.run_and_retry(work, customer_id)
    return {
        "pour_id": pour_id,
        "stage": "called_off",
        "called_off_reason": clean_reason,
        "called_off_by": principal.user_id,
    }


def close_pour(principal: Principal, pour_id: str) -> dict[str, Any]:
    repo.resolve_record("pours", principal.customer_id, pour_id, "Pour")
    require_permission(principal, roles.POUR_CLOSE)
    customer_id = principal.customer_id
    now = repo.now()

    def work(t: Any) -> None:
        pour = _read_pour_in_tx(t, pour_id)
        if pour["stage"] == "called_off":
            raise conflict("A called-off pour cannot be closed")
        if pour["stage"] == "closed":
            raise conflict("The pour is already closed")
        if pour["stage"] != "formwork_removed":
            raise conflict(
                f"The pour is {pour['stage']} and can close only from formwork_removed"
            )
        inspections = t.read("inspections", {"pour_id": pour_id})
        for inspection in inspections:
            if inspection.get("status") != "passed" or not bool(inspection.get("approval_valid")):
                raise conflict(
                    "The pour cannot close while an inspection request on it is not passed and still valid"
                )
        ncrs = t.read("non_conformances", {"pour_id": pour_id})
        for ncr in ncrs:
            status = ncr.get("status")
            if status not in ("closed", "not_a_non_conformance"):
                raise conflict(
                    "The pour cannot close while a non-conformance on it is open or awaiting reapproval"
                )
            if status == "closed" and not bool(ncr.get("approval_valid")):
                raise conflict(
                    "The pour cannot close while a non-conformance close-out is awaiting approval"
                )
        sets = t.read("cylinder_sets", {"pour_id": pour_id})
        for cylinder_set in sets:
            cylinders = t.read("cylinders", {"set_id": cylinder_set["id"]})
            for cylinder in cylinders:
                if cylinder.get("status") not in ("broken", "not_tested"):
                    raise conflict(
                        "The pour cannot close while a cylinder set on it has a cylinder without a break result or a not-tested marking"
                    )
        new_stage = advance(pour["stage"], "closed")
        t.update(
            "pours",
            {"stage": new_stage, "closed_at": now, "closed_by": principal.user_id, "updated_at": now},
            {"id": pour_id},
        )
        _transition_history(t, customer_id, principal, pour_id, pour["stage"], new_stage, "Pour closed", now)

    database_adapter.run_and_retry(work, customer_id)
    return {
        "pour_id": pour_id,
        "stage": "closed",
        "closed_at": clock.iso_datetime(now),
    }


def delete_pour(principal: Principal, pour_id: str) -> dict[str, Any]:
    repo.resolve_record("pours", principal.customer_id, pour_id, "Pour")
    require_permission(principal, roles.POUR_DELETE)
    customer_id = principal.customer_id

    def work(t: Any) -> None:
        pour = _read_pour_in_tx(t, pour_id)
        for table, label in (
            ("inspections", "inspection requests"),
            ("removal_requests", "removal requests"),
            ("cylinder_sets", "cylinder sets"),
            ("non_conformances", "non-conformances"),
        ):
            if t.read(table, {"pour_id": pour_id}):
                raise conflict(
                    f"The pour cannot be removed while {label} rest on it"
                )
        t.delete("pours", {"id": pour_id})
        t.delete("history", {"record_type": _RECORD, "record_id": pour_id})

    database_adapter.run_and_retry(work, customer_id)
    return {"pour_id": pour_id, "deleted": True}


def correct_pour(
    principal: Principal,
    pour_id: str,
    field: str,
    new_value: str,
    reason: str,
) -> dict[str, Any]:
    pour = repo.resolve_record("pours", principal.customer_id, pour_id, "Pour")
    corrections_service.require_whitelisted(_RECORD, field)
    clean_reason = repo.require_text(reason, "reason")
    locked_now = is_locked(pour)
    corrections_service.authorize(principal, _RECORD, entered_by=pour.get("created_by"), locked=locked_now)

    if field in ("reference", "element", "location", "mix"):
        parsed: Any = corrections_service.text_value(new_value)
    elif field == "planned_date":
        parsed = corrections_service.date_value(new_value)
    elif field == "placed_at":
        parsed = corrections_service.datetime_value(new_value)
        if clock.is_future_datetime(parsed):
            raise unprocessable("new_value cannot be in the future for placed_at", field="new_value")
    elif field == "called_off_reason":
        parsed = corrections_service.text_value(new_value)
    else:
        raise unprocessable(f"field must be one of {', '.join(policy.POUR_CORRECTABLE_FIELDS)}", field="field")

    customer_id = principal.customer_id
    now = repo.now()
    result_box: dict[str, Any] = {}

    def work(t: Any) -> None:
        current = _read_pour_in_tx(t, pour_id)
        locked = is_locked(current)
        corrections_service.authorize(principal, _RECORD, entered_by=current.get("created_by"), locked=locked)
        if field == "placed_at" and current.get("placed_at") is None:
            raise conflict("The pour has no placement to correct; record placement through the placement action")
        if field == "called_off_reason" and current.get("stage") != "called_off":
            raise conflict("called_off_reason can be corrected only while the pour is called off")
        old_value = current.get(field)
        corrections_service.require_change(old_value, parsed)
        if field == "reference":
            existing = t.read("pours", {"reference": parsed})
            if any(row["id"] != pour_id for row in existing):
                raise unprocessable("reference is already used by another pour of this customer", field="reference")
        update_values = {field: parsed, "updated_at": now}
        repo.update_catching_unique(
            t,
            "pours",
            update_values,
            {"id": pour_id},
            field="reference",
            message="reference is already used by another pour of this customer",
        )
        entry_id = corrections_service.write_history(
            t,
            customer_id,
            _RECORD,
            pour_id,
            field,
            old_value,
            parsed,
            clean_reason,
            principal,
            now,
        )
        approval_invalidated = False
        if field in ("element", "mix"):
            passed = t.read("inspections", {"pour_id": pour_id, "status": "passed", "approval_valid": True})
            for inspection in passed:
                t.update(
                    "inspections",
                    {"status": "open", "approval_valid": False, "updated_at": now},
                    {"id": inspection["id"]},
                )
                repo.insert_history(
                    t,
                    customer_id,
                    "inspection",
                    inspection["id"],
                    "approval_invalidated",
                    "status",
                    "passed",
                    "open",
                    clean_reason,
                    principal.user_id,
                    now,
                )
                approval_invalidated = True
        result_box.update(
            {
                "correction_id": entry_id,
                "pour_id": pour_id,
                "field": field,
                "old_value": repo.as_text(old_value),
                "new_value": repo.as_text(parsed),
                "reason": clean_reason,
                "changed_by": principal.user_id,
                "changed_at": clock.iso_datetime(now),
                "approval_invalidated": approval_invalidated,
            }
        )
        result_box["_locked"] = locked

    database_adapter.run_and_retry(work, customer_id)
    if result_box.get("_locked"):
        corrections_service.audit_locked(
            customer_id,
            principal,
            _RECORD,
            pour_id,
            field,
            result_box["old_value"],
            result_box["new_value"],
            clean_reason,
        )
    result_box.pop("_locked", None)
    return result_box
