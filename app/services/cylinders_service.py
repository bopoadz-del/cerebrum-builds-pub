"""Cylinder sets, cylinders, break results, not-tested markings and corrections."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from app.config import policy
from app.core import roles, time as clock
from app.core.auth import Principal, require_permission
from app.core.errors import conflict, not_found, unprocessable
from app.db import repo
from app.integrations import database_adapter
from app.services import corrections_service, nonconformances_service, notifications_service

_RECORD = "cylinder_set"
_BREAK = "cylinder_break"
_FOUR = Decimal("0.0001")


def _quantize(value: Decimal) -> Decimal:
    return value.quantize(_FOUR, rounding=ROUND_HALF_UP)


def _positive_decimal(value: Any, field: str = "required_strength_mpa") -> Decimal:
    if isinstance(value, bool) or value is None:
        raise unprocessable(f"{field} must be a number more than zero", field=field)
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise unprocessable(f"{field} must be a number more than zero", field=field) from exc
    if not number.is_finite():
        raise unprocessable(f"{field} must be a finite number", field=field)
    if number <= 0:
        raise unprocessable(f"{field} must be more than zero", field=field)
    return _quantize(number)


def _strength_decimal(value: Any, field: str = "strength_mpa") -> Decimal:
    if isinstance(value, bool) or value is None:
        raise unprocessable(f"{field} must be a number of zero or more", field=field)
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise unprocessable(f"{field} must be a number of zero or more", field=field) from exc
    if not number.is_finite():
        raise unprocessable(f"{field} must be a finite number", field=field)
    if number < 0:
        raise unprocessable(f"{field} must not be below zero", field=field)
    return _quantize(number)


def _read_set_in_tx(t: Any, set_id: str) -> dict[str, Any]:
    rows = t.read("cylinder_sets", {"id": set_id})
    if not rows:
        raise not_found("Cylinder set not found")
    return rows[0]


def _read_break_in_tx(t: Any, break_id: str) -> dict[str, Any]:
    rows = t.read("cylinder_breaks", {"id": break_id})
    if not rows:
        raise not_found("Cylinder break not found")
    return rows[0]


def _read_pour_in_tx(t: Any, pour_id: str) -> dict[str, Any]:
    rows = t.read("pours", {"id": pour_id})
    if not rows:
        raise not_found("Pour not found")
    return rows[0]


def _read_cylinder(t: Any, set_id: str, cylinder_number: int) -> dict[str, Any]:
    rows = t.read("cylinders", {"set_id": set_id, "cylinder_number": cylinder_number})
    if not rows:
        raise unprocessable(
            "cylinder_number does not name a cylinder of this set",
            field="cylinder_number",
        )
    return rows[0]


def _cylinders_for(customer_id: str, set_row: dict[str, Any]) -> list[dict[str, Any]]:
    rows = [
        row
        for row in repo.customer_rows("cylinders", customer_id)
        if row.get("set_id") == set_row["id"]
    ]
    rows.sort(key=lambda row: row.get("cylinder_number"))
    ages = list(set_row.get("break_ages_days") or [])
    today = clock.today()
    result = []
    for row in rows:
        number = int(row["cylinder_number"])
        age = ages[number - 1] if 0 < number <= len(ages) else None
        due_date = clock.add_days(set_row["cast_date"], age) if age is not None else None
        result.append(
            {
                "cylinder_number": number,
                "status": row["status"],
                "break_age_days": age,
                "due_date": clock.iso_date(due_date),
                "days_until_due": clock.days_between(today, due_date) if due_date is not None else None,
                "not_tested_reason": row.get("not_tested_reason"),
                "not_tested_by": row.get("not_tested_by"),
                "not_tested_at": clock.iso_datetime(row.get("not_tested_at")),
            }
        )
    return result


def _serialize_break(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "break_id": row["id"],
        "cylinder_set_id": row["set_id"],
        "cylinder_number": row["cylinder_number"],
        "strength_mpa": repo.as_number(row.get("strength_mpa")),
        "break_date": clock.iso_date(row.get("break_date")),
        "recorded_by": row.get("recorded_by"),
        "recorded_at": clock.iso_datetime(row.get("recorded_at")),
        "active": bool(row.get("active")),
        "replaced": not bool(row.get("active")),
        "replaced_break_id": row.get("replaced_break_id"),
        "replaced_by_break_id": row.get("replaced_by_break_id"),
        "is_correction": bool(row.get("is_correction")),
    }


def _set_summary(customer_id: str, row: dict[str, Any]) -> dict[str, Any]:
    cylinders = _cylinders_for(customer_id, row)
    remaining = sum(1 for cylinder in cylinders if cylinder["status"] == "pending")
    return {
        "cylinder_set_id": row["id"],
        "pour_id": row["pour_id"],
        "cylinder_count": int(row["cylinder_count"]),
        "cast_date": clock.iso_date(row["cast_date"]),
        "required_strength_mpa": repo.as_number(row.get("required_strength_mpa")),
        "break_ages_days": list(row.get("break_ages_days") or []),
        "status": row["status"],
        "remaining_cylinders": remaining,
        "cylinders": cylinders,
        "created_by": row.get("created_by"),
        "created_at": clock.iso_datetime(row.get("created_at")),
    }


def _recompute_set_status(t: Any, set_id: str, customer_id: str, principal: Principal, now: datetime) -> str:
    cylinders = t.read("cylinders", {"set_id": set_id})
    status = "complete" if cylinders and all(c.get("status") in ("broken", "not_tested") for c in cylinders) else "open"
    sets = t.read("cylinder_sets", {"id": set_id})
    if sets and sets[0].get("status") != status:
        old_status = sets[0].get("status")
        t.update("cylinder_sets", {"status": status, "updated_at": now}, {"id": set_id})
        repo.insert_history(
            t,
            customer_id,
            _RECORD,
            set_id,
            "status_change",
            "status",
            old_status,
            status,
            "Cylinder set status updated",
            principal.user_id,
            now,
        )
    return status


def _ncr_requirement(set_row: dict[str, Any], strength: Decimal) -> str:
    return (
        f"Cylinder strength {repo.as_text(strength)} MPa is below the required strength "
        f"{repo.as_text(set_row.get('required_strength_mpa'))} MPa"
    )


def cast_cylinder_set(
    principal: Principal,
    pour_id: str,
    cylinder_count: int,
    cast_date: date,
    required_strength_mpa: float,
    break_ages_days: list[int],
) -> dict[str, Any]:
    repo.resolve_record("pours", principal.customer_id, pour_id, "Pour")
    require_permission(principal, roles.CYLINDER_CAST)
    if isinstance(cylinder_count, bool) or not isinstance(cylinder_count, int) or cylinder_count < 1:
        raise unprocessable("cylinder_count must be a whole number of one or more", field="cylinder_count")
    cast = clock.parse_date(cast_date, field="cast_date")
    if clock.is_future_date(cast):
        raise unprocessable("cast_date cannot be in the future", field="cast_date")
    required = _positive_decimal(required_strength_mpa, "required_strength_mpa")
    if not isinstance(break_ages_days, list):
        raise unprocessable("break_ages_days must be a list of whole days", field="break_ages_days")
    ages: list[int] = []
    for item in break_ages_days:
        if isinstance(item, bool) or not isinstance(item, int) or item < 1:
            raise unprocessable("each break age must be a whole number of days, one or more", field="break_ages_days")
        ages.append(item)
    if len(ages) != cylinder_count:
        raise unprocessable("break_ages_days must have one age for each cylinder", field="break_ages_days")
    customer_id = principal.customer_id
    now = repo.now()
    set_id = repo.new_id()

    def work(t: Any) -> None:
        pour = _read_pour_in_tx(t, pour_id)
        if pour["stage"] not in policy.PLACED_STAGES:
            raise conflict(
                f"A cylinder set can be cast only after the pour's concrete is placed; the pour is {pour['stage']}"
            )
        t.insert(
            "cylinder_sets",
            {
                "id": set_id,
                "customer_id": customer_id,
                "pour_id": pour_id,
                "cylinder_count": cylinder_count,
                "cast_date": cast,
                "required_strength_mpa": required,
                "break_ages_days": ages,
                "status": "open",
                "created_by": principal.user_id,
                "created_at": now,
                "updated_at": now,
            },
        )
        for number in range(1, cylinder_count + 1):
            t.insert(
                "cylinders",
                {
                    "id": repo.new_id(),
                    "customer_id": customer_id,
                    "set_id": set_id,
                    "cylinder_number": number,
                    "status": "pending",
                    "created_at": now,
                    "updated_at": now,
                },
            )

    database_adapter.run_and_retry(work, customer_id)
    return {
        "cylinder_set_id": set_id,
        "pour_id": pour_id,
        "cylinder_count": cylinder_count,
        "cast_date": clock.iso_date(cast),
        "required_strength_mpa": float(required),
        "break_ages_days": ages,
        "status": "open",
    }


def list_cylinder_sets(principal: Principal, pour_id: str) -> dict[str, Any]:
    repo.resolve_record("pours", principal.customer_id, pour_id, "Pour")
    require_permission(principal, roles.READ)
    rows = [row for row in repo.customer_rows("cylinder_sets", principal.customer_id) if row.get("pour_id") == pour_id]
    rows.sort(key=lambda row: (row.get("created_at"), row.get("id")), reverse=True)
    return {
        "cylinder_sets": [_set_summary(principal.customer_id, row) for row in rows],
        "total": len(rows),
    }


def _set_history(customer_id: str, set_id: str, break_ids: list[str]) -> list[dict[str, Any]]:
    entries = list(repo.history_for(customer_id, _RECORD, set_id))
    for break_id in break_ids:
        entries.extend(repo.history_for(customer_id, _BREAK, break_id))
    entries.sort(key=lambda item: (item.get("changed_at") or "", item.get("history_id") or ""))
    return entries


def get_cylinder_set(principal: Principal, set_id: str) -> dict[str, Any]:
    row = repo.resolve_record("cylinder_sets", principal.customer_id, set_id, "Cylinder set")
    require_permission(principal, roles.READ)
    cylinders = _cylinders_for(principal.customer_id, row)
    breaks_rows = [
        item
        for item in repo.customer_rows("cylinder_breaks", principal.customer_id)
        if item.get("set_id") == set_id
    ]
    breaks_rows.sort(key=lambda item: (item.get("recorded_at"), item.get("id")))
    breaks = [_serialize_break(item) for item in breaks_rows]
    history = _set_history(principal.customer_id, set_id, [item["id"] for item in breaks_rows])
    return {
        "cylinder_set_id": row["id"],
        "pour_id": row["pour_id"],
        "cylinder_count": int(row["cylinder_count"]),
        "cast_date": clock.iso_date(row["cast_date"]),
        "required_strength_mpa": repo.as_number(row.get("required_strength_mpa")),
        "break_ages_days": list(row.get("break_ages_days") or []),
        "status": row["status"],
        "cylinders": cylinders,
        "breaks": breaks,
        "history": history,
    }


def record_break(
    principal: Principal,
    set_id: str,
    cylinder_number: int,
    strength_mpa: float,
    break_date: date,
) -> dict[str, Any]:
    repo.resolve_record("cylinder_sets", principal.customer_id, set_id, "Cylinder set")
    require_permission(principal, roles.CYLINDER_RECORD)
    if isinstance(cylinder_number, bool) or not isinstance(cylinder_number, int) or cylinder_number < 1:
        raise unprocessable("cylinder_number must be a whole number of one or more", field="cylinder_number")
    strength = _strength_decimal(strength_mpa, "strength_mpa")
    break_day = clock.parse_date(break_date, field="break_date")
    if clock.is_future_date(break_day):
        raise unprocessable("break_date cannot be in the future", field="break_date")
    customer_id = principal.customer_id
    now = repo.now()
    break_id = repo.new_id()
    box: dict[str, Any] = {}

    def work(t: Any) -> None:
        cylinder_set = _read_set_in_tx(t, set_id)
        pour = _read_pour_in_tx(t, cylinder_set["pour_id"])
        if pour["stage"] not in policy.PLACED_STAGES:
            raise conflict(
                f"A break result can be recorded only after the pour's concrete is placed; the pour is {pour['stage']}"
            )
        if break_day < cylinder_set["cast_date"]:
            raise unprocessable("break_date cannot be before the casting day", field="break_date")
        cylinder = _read_cylinder(t, set_id, cylinder_number)
        if cylinder["status"] != "pending":
            raise conflict(
                f"Cylinder {cylinder_number} is {cylinder['status']}; it cannot take a new break or not-tested marking"
            )
        t.insert(
            "cylinder_breaks",
            {
                "id": break_id,
                "customer_id": customer_id,
                "set_id": set_id,
                "cylinder_id": cylinder["id"],
                "cylinder_number": cylinder_number,
                "strength_mpa": strength,
                "break_date": break_day,
                "recorded_by": principal.user_id,
                "recorded_at": now,
                "active": True,
                "is_correction": False,
                "updated_at": now,
            },
        )
        t.update("cylinders", {"status": "broken", "updated_at": now}, {"id": cylinder["id"]})
        repo.insert_history(
            t,
            customer_id,
            _RECORD,
            set_id,
            "break_record",
            f"cylinder_{cylinder_number}.strength_mpa",
            "",
            strength,
            "Break result recorded",
            principal.user_id,
            now,
        )
        below = strength < _quantize(Decimal(str(cylinder_set["required_strength_mpa"])))
        ncr_row = None
        if below:
            ncr_row = nonconformances_service.create_ncr_in_tx(
                t,
                customer_id,
                cylinder_set["pour_id"],
                _ncr_requirement(cylinder_set, strength),
                "strength",
                principal.user_id,
                now,
                source_break_id=break_id,
            )
        set_status = _recompute_set_status(t, set_id, customer_id, principal, now)
        box.update(
            {
                "break_id": break_id,
                "cylinder_set_id": set_id,
                "cylinder_number": cylinder_number,
                "strength_mpa": float(strength),
                "break_date": clock.iso_date(break_day),
                "below_required_strength": below,
                "set_status": set_status,
                "pour_reference": pour["reference"],
                "ncr_id": ncr_row["id"] if ncr_row else None,
            }
        )

    database_adapter.run_and_retry(work, customer_id)
    if box.get("below_required_strength"):
        notifications_service.notify_break_below_strength(
            customer_id,
            box["pour_reference"],
            principal.user_id,
        )
    box.pop("pour_reference", None)
    box.pop("ncr_id", None)
    return box


def mark_not_tested(principal: Principal, set_id: str, cylinder_number: int, reason: str) -> dict[str, Any]:
    repo.resolve_record("cylinder_sets", principal.customer_id, set_id, "Cylinder set")
    require_permission(principal, roles.CYLINDER_RECORD)
    if isinstance(cylinder_number, bool) or not isinstance(cylinder_number, int) or cylinder_number < 1:
        raise unprocessable("cylinder_number must be a whole number of one or more", field="cylinder_number")
    clean_reason = repo.require_text(reason, "reason")
    customer_id = principal.customer_id
    now = repo.now()
    box: dict[str, Any] = {}

    def work(t: Any) -> None:
        cylinder_set = _read_set_in_tx(t, set_id)
        pour = _read_pour_in_tx(t, cylinder_set["pour_id"])
        if pour["stage"] not in policy.PLACED_STAGES:
            raise conflict(
                f"A cylinder can be marked not tested only after the pour's concrete is placed; the pour is {pour['stage']}"
            )
        cylinder = _read_cylinder(t, set_id, cylinder_number)
        if cylinder["status"] != "pending":
            raise conflict(
                f"Cylinder {cylinder_number} is {cylinder['status']}; it cannot take a new break or not-tested marking"
            )
        t.update(
            "cylinders",
            {
                "status": "not_tested",
                "not_tested_reason": clean_reason,
                "not_tested_by": principal.user_id,
                "not_tested_at": now,
                "updated_at": now,
            },
            {"id": cylinder["id"]},
        )
        repo.insert_history(
            t,
            customer_id,
            _RECORD,
            set_id,
            "not_tested",
            f"cylinder_{cylinder_number}.not_tested_reason",
            "",
            clean_reason,
            "Cylinder marked not tested",
            principal.user_id,
            now,
        )
        set_status = _recompute_set_status(t, set_id, customer_id, principal, now)
        box.update(
            {
                "cylinder_set_id": set_id,
                "cylinder_number": cylinder_number,
                "status": "not_tested",
                "set_status": set_status,
                "reason": clean_reason,
            }
        )

    database_adapter.run_and_retry(work, customer_id)
    return box


def correct_set(
    principal: Principal,
    set_id: str,
    field: str,
    new_value: str,
    reason: str,
    cylinder_number: int | None = None,
) -> dict[str, Any]:
    row = repo.resolve_record("cylinder_sets", principal.customer_id, set_id, "Cylinder set")
    corrections_service.require_whitelisted(_RECORD, field)
    clean_reason = repo.require_text(reason, "reason")
    pour = repo.resolve_record("pours", principal.customer_id, row["pour_id"], "Pour")
    locked_now = pour["stage"] == "closed"
    corrections_service.authorize(principal, _RECORD, entered_by=row.get("created_by"), locked=locked_now)

    parsed: Any
    if field == "cylinder_count":
        parsed = corrections_service.integer_value(new_value, minimum=1)
    elif field == "cast_date":
        parsed = corrections_service.date_value(new_value)
    elif field == "required_strength_mpa":
        parsed = corrections_service.decimal_value(new_value, minimum=Decimal("0"), allow_zero=False)
    elif field == "break_ages_days":
        parsed = corrections_service.integer_list_value(new_value)
    elif field == "not_tested_reason":
        if cylinder_number is None:
            raise unprocessable("cylinder_number is required to correct not_tested_reason", field="cylinder_number")
        parsed = corrections_service.text_value(new_value)
    else:
        raise unprocessable(f"field must be one of {', '.join(policy.CYLINDER_SET_CORRECTABLE_FIELDS)}", field="field")

    customer_id = principal.customer_id
    now = repo.now()
    box: dict[str, Any] = {}

    def work(t: Any) -> None:
        current = _read_set_in_tx(t, set_id)
        current_pour = _read_pour_in_tx(t, current["pour_id"])
        if current_pour["stage"] == "called_off":
            raise conflict("The pour is called off and takes no cylinder set correction")
        if current_pour["stage"] not in (*policy.PLACED_STAGES, "closed"):
            raise conflict(
                f"The pour is {current_pour['stage']}; a cylinder set can be corrected only while its concrete is placed or the pour is closed"
            )
        locked = current_pour["stage"] == "closed"
        corrections_service.authorize(principal, _RECORD, entered_by=current.get("created_by"), locked=locked)
        raised_rows: list[dict[str, Any]] = []
        if field == "cylinder_count":
            new_count = int(parsed)
            current_count = int(current["cylinder_count"])
            if new_count > current_count:
                raise unprocessable(
                    "cylinder_count cannot rise after casting",
                    field="new_value",
                )
            corrections_service.require_change(current_count, new_count)
            cylinders = t.read("cylinders", {"set_id": set_id})
            removed_numbers = []
            for cylinder in cylinders:
                number = int(cylinder["cylinder_number"])
                if number > new_count:
                    if cylinder.get("status") != "pending":
                        raise conflict(
                            "cylinder_count cannot be lowered below a cylinder already broken or marked not tested"
                        )
                    removed_numbers.append(cylinder)
            ages = list(current.get("break_ages_days") or [])
            new_ages = ages[:new_count]
            if len(new_ages) != new_count:
                raise unprocessable("break_ages_days must have one age for each cylinder", field="new_value")
            for cylinder in removed_numbers:
                t.delete("cylinders", {"id": cylinder["id"]})
            values: dict[str, Any] = {"cylinder_count": new_count, "break_ages_days": new_ages, "updated_at": now}
            t.update("cylinder_sets", values, {"id": set_id})
            entry_id = corrections_service.write_history(
                t, customer_id, _RECORD, set_id, field, current_count, new_count, clean_reason, principal, now
            )
            if new_ages != ages:
                corrections_service.write_history(
                    t,
                    customer_id,
                    _RECORD,
                    set_id,
                    "break_ages_days",
                    ages,
                    new_ages,
                    clean_reason,
                    principal,
                    now,
                )
            _recompute_set_status(t, set_id, customer_id, principal, now)
            old_value = current_count
            new_value_out = new_count
        elif field == "cast_date":
            corrections_service.require_change(current["cast_date"], parsed)
            if parsed > current["cast_date"]:
                raise unprocessable("cast_date cannot be later than the recorded casting day", field="new_value")
            if clock.is_future_date(parsed):
                raise unprocessable("new_value cannot be in the future for cast_date", field="new_value")
            breaks = t.read("cylinder_breaks", {"set_id": set_id})
            if any(break_row.get("break_date") and break_row["break_date"] < parsed for break_row in breaks):
                raise conflict("cast_date cannot be later than a recorded break date")
            t.update("cylinder_sets", {"cast_date": parsed, "updated_at": now}, {"id": set_id})
            entry_id = corrections_service.write_history(
                t, customer_id, _RECORD, set_id, field, current["cast_date"], parsed, clean_reason, principal, now
            )
            old_value = current["cast_date"]
            new_value_out = parsed
        elif field == "required_strength_mpa":
            corrections_service.require_change(current.get("required_strength_mpa"), parsed)
            t.update("cylinder_sets", {"required_strength_mpa": parsed, "updated_at": now}, {"id": set_id})
            entry_id = corrections_service.write_history(
                t,
                customer_id,
                _RECORD,
                set_id,
                field,
                current.get("required_strength_mpa"),
                parsed,
                clean_reason,
                principal,
                now,
            )
            # Re-evaluate every counted (active) break against the new required strength.
            breaks = t.read("cylinder_breaks", {"set_id": set_id, "active": True})
            ncrs = t.read("non_conformances", {"pour_id": current["pour_id"]})
            for break_row in breaks:
                if break_row.get("strength_mpa") is None:
                    continue
                strength = _quantize(Decimal(str(break_row["strength_mpa"])))
                if strength >= parsed:
                    continue
                chain_ids = _break_chain_ids(t, break_row)
                covered = any(
                    ncr.get("source_break_id") in chain_ids
                    for ncr in ncrs
                )
                if covered:
                    continue
                raised = nonconformances_service.create_ncr_in_tx(
                    t,
                    customer_id,
                    current["pour_id"],
                    _ncr_requirement({**current, "required_strength_mpa": parsed}, strength),
                    "strength",
                    principal.user_id,
                    now,
                    source_break_id=break_row["id"],
                )
                raised_rows.append(raised)
                ncrs.append(raised)
            old_value = current.get("required_strength_mpa")
            new_value_out = parsed
        elif field == "break_ages_days":
            current_ages = list(current.get("break_ages_days") or [])
            if len(parsed) != int(current["cylinder_count"]):
                raise unprocessable("break_ages_days must have one age for each cylinder", field="new_value")
            corrections_service.require_change(current_ages, parsed)
            t.update("cylinder_sets", {"break_ages_days": parsed, "updated_at": now}, {"id": set_id})
            entry_id = corrections_service.write_history(
                t, customer_id, _RECORD, set_id, field, current_ages, parsed, clean_reason, principal, now
            )
            old_value = current_ages
            new_value_out = parsed
        elif field == "not_tested_reason":
            assert cylinder_number is not None
            cylinder = _read_cylinder(t, set_id, cylinder_number)
            if cylinder["status"] != "not_tested":
                raise conflict("not_tested_reason can be corrected only on a cylinder marked not tested")
            corrections_service.require_change(cylinder.get("not_tested_reason"), parsed)
            t.update("cylinders", {"not_tested_reason": parsed, "updated_at": now}, {"id": cylinder["id"]})
            entry_id = corrections_service.write_history(
                t,
                customer_id,
                _RECORD,
                set_id,
                "not_tested_reason",
                cylinder.get("not_tested_reason"),
                parsed,
                f"{clean_reason} (cylinder {cylinder_number})",
                principal,
                now,
            )
            old_value = cylinder.get("not_tested_reason")
            new_value_out = parsed
        else:
            raise unprocessable(f"field must be one of {', '.join(policy.CYLINDER_SET_CORRECTABLE_FIELDS)}", field="field")

        box.update(
            {
                "correction_id": entry_id,
                "cylinder_set_id": set_id,
                "field": field,
                "old_value": repo.as_text(old_value),
                "new_value": repo.as_text(new_value_out),
                "reason": clean_reason,
                "changed_by": principal.user_id,
                "changed_at": clock.iso_datetime(now),
                "non_conformances_raised": len(raised_rows),
                "_locked": locked,
                "_raised": raised_rows,
                "_pour_reference": current_pour["reference"],
            }
        )

    database_adapter.run_and_retry(work, customer_id)
    if box.get("_locked"):
        corrections_service.audit_locked(
            customer_id,
            principal,
            _RECORD,
            set_id,
            field,
            box["old_value"],
            box["new_value"],
            clean_reason,
        )
    for _row in box.get("_raised") or []:
        notifications_service.notify_ncr_raised(
            customer_id,
            box["_pour_reference"],
            _row["requirement"],
            principal.user_id,
        )
    box.pop("_locked", None)
    box.pop("_raised", None)
    box.pop("_pour_reference", None)
    return box


def _break_chain_ids(t: Any, break_row: dict[str, Any]) -> set[str]:
    ids = {break_row["id"]}
    cursor = break_row
    seen = set()
    while cursor.get("replaced_break_id") and cursor["replaced_break_id"] not in seen:
        seen.add(cursor["replaced_break_id"])
        rows = t.read("cylinder_breaks", {"id": cursor["replaced_break_id"]})
        if not rows:
            break
        cursor = rows[0]
        ids.add(cursor["id"])
    return ids


def correct_break(
    principal: Principal,
    break_id: str,
    field: str,
    new_value: str,
    reason: str,
) -> dict[str, Any]:
    row = repo.resolve_record("cylinder_breaks", principal.customer_id, break_id, "Cylinder break")
    corrections_service.require_whitelisted(_BREAK, field)
    clean_reason = repo.require_text(reason, "reason")
    cylinder_set = repo.resolve_record("cylinder_sets", principal.customer_id, row["set_id"], "Cylinder set")
    pour = repo.resolve_record("pours", principal.customer_id, cylinder_set["pour_id"], "Pour")
    locked_now = pour["stage"] == "closed"
    corrections_service.authorize(principal, _BREAK, entered_by=row.get("recorded_by"), locked=locked_now)
    if field == "strength_mpa":
        parsed: Any = corrections_service.decimal_value(new_value, minimum=Decimal("0"), allow_zero=True)
    elif field == "break_date":
        parsed = corrections_service.date_value(new_value)
        if clock.is_future_date(parsed):
            raise unprocessable("new_value cannot be in the future for break_date", field="new_value")
    else:
        raise unprocessable(f"field must be one of {', '.join(policy.CYLINDER_BREAK_CORRECTABLE_FIELDS)}", field="field")

    customer_id = principal.customer_id
    now = repo.now()
    new_break_id = repo.new_id()
    box: dict[str, Any] = {}

    def work(t: Any) -> None:
        current = _read_break_in_tx(t, break_id)
        if not bool(current.get("active")):
            raise conflict("This break result has already been replaced; correct the current break result instead")
        current_set = _read_set_in_tx(t, current["set_id"])
        current_pour = _read_pour_in_tx(t, current_set["pour_id"])
        if current_pour["stage"] == "called_off":
            raise conflict("The pour is called off and takes no cylinder break correction")
        if current_pour["stage"] not in (*policy.PLACED_STAGES, "closed"):
            raise conflict(
                f"The pour is {current_pour['stage']}; a break result can be corrected only while its concrete is placed or the pour is closed"
            )
        locked = current_pour["stage"] == "closed"
        corrections_service.authorize(principal, _BREAK, entered_by=current.get("recorded_by"), locked=locked)
        old_value = current.get(field)
        corrections_service.require_change(old_value, parsed)
        new_strength = parsed if field == "strength_mpa" else current["strength_mpa"]
        new_date = parsed if field == "break_date" else current["break_date"]
        if new_date < current_set["cast_date"]:
            raise unprocessable("break_date cannot be before the casting day", field="new_value")
        t.insert(
            "cylinder_breaks",
            {
                "id": new_break_id,
                "customer_id": customer_id,
                "set_id": current["set_id"],
                "cylinder_id": current["cylinder_id"],
                "cylinder_number": current["cylinder_number"],
                "strength_mpa": new_strength,
                "break_date": new_date,
                "recorded_by": principal.user_id,
                "recorded_at": now,
                "active": True,
                "replaced_break_id": current["id"],
                "is_correction": True,
                "updated_at": now,
            },
        )
        t.update(
            "cylinder_breaks",
            {"active": False, "replaced_by_break_id": new_break_id, "updated_at": now},
            {"id": current["id"]},
        )
        entry_id = corrections_service.write_history(
            t,
            customer_id,
            _BREAK,
            new_break_id,
            field,
            old_value,
            parsed,
            clean_reason,
            principal,
            now,
        )
        required = _quantize(Decimal(str(current_set["required_strength_mpa"])))
        below = _quantize(Decimal(str(new_strength))) < required
        covered = False
        if below:
            chain_ids = _break_chain_ids(t, current) | {new_break_id}
            ncrs = t.read("non_conformances", {"pour_id": current_set["pour_id"]})
            covered = any(ncr.get("source_break_id") in chain_ids for ncr in ncrs)
        raised_row = None
        non_conformance_required = False
        if below and not covered:
            non_conformance_required = True
            raised_row = nonconformances_service.create_ncr_in_tx(
                t,
                customer_id,
                current_set["pour_id"],
                _ncr_requirement(current_set, _quantize(Decimal(str(new_strength)))),
                "strength",
                principal.user_id,
                now,
                source_break_id=new_break_id,
            )
        box.update(
            {
                "break_id": new_break_id,
                "replaced_break_id": current["id"],
                "cylinder_set_id": current["set_id"],
                "field": field,
                "old_value": repo.as_text(old_value),
                "new_value": repo.as_text(parsed),
                "reason": clean_reason,
                "changed_by": principal.user_id,
                "changed_at": clock.iso_datetime(now),
                "non_conformance_required": non_conformance_required,
                "_locked": locked,
                "_raised": raised_row,
                "_pour_reference": current_pour["reference"],
                "_below": below,
            }
        )

    database_adapter.run_and_retry(work, customer_id)
    if box.get("_locked"):
        corrections_service.audit_locked(
            customer_id,
            principal,
            _BREAK,
            box["break_id"],
            field,
            box["old_value"],
            box["new_value"],
            clean_reason,
        )
    if box.get("_raised"):
        notifications_service.notify_break_below_strength(
            customer_id,
            box["_pour_reference"],
            principal.user_id,
        )
        notifications_service.notify_ncr_raised(
            customer_id,
            box["_pour_reference"],
            box["_raised"]["requirement"],
            principal.user_id,
        )
    for key in ("_locked", "_raised", "_pour_reference", "_below"):
        box.pop(key, None)
    return box
