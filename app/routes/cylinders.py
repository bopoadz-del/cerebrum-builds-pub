"""Cylinder sets and break results: cast on placed pours, break on/after due day, low results raise an NCR."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Optional

from fastapi import APIRouter, BackgroundTasks, Body, Depends, Query

from .. import clock
from .. import db as dbmod
from ..errors import bad_value, conflict, forbidden, require_fields, require_text
from ..security import Context, get_context, require_roles
from ..services import audit_service, concrete_math, corrections, notification_service, records

router = APIRouter()

TEST_STATES = ("cast", "awaited", "broken", "written_off")
CORRECTABLE_FIELDS = ("load_kn", "diameter_mm", "specified_strength_mpa", "cast_date", "broken_on", "crushed_by", "specimen_id")


def _create_failed_ncr(t: Any, ctx: Context, pour: dict[str, Any], test: dict[str, Any], strength: Decimal,
                       specified: Decimal) -> tuple[int, str]:
    sc = records.team_scope(t, ctx)
    existing = sc.read("non_conformances", {"cylinder_test_id": test["id"]}, limit=1)
    if existing:
        return existing[0]["id"], existing[0]["reference"]
    reference = records.next_ncr_reference(sc)
    now = clock.now_utc()
    description = (
        f"Cylinder test {test.get('specimen_id')} at {test.get('break_age_days')} days failed for pour "
        f"{pour.get('reference')}: strength {records.dec_str(strength)} MPa is below the specified "
        f"{records.dec_str(specified)} MPa."
    )
    ncr_id = sc.insert("non_conformances", {
        "pour_id": pour["id"],
        "inspection_request_id": None,
        "cylinder_test_id": test["id"],
        "reference": reference,
        "description": description,
        "location": pour.get("area_element") or "cylinder test",
        "found_at": now,
        "found_by": ctx.user_id,
        "state": "raised",
        "created_at": now,
    })
    return int(ncr_id), reference


def _send_failure_alerts(db: Any, ctx: Context, pour: dict[str, Any], test: dict[str, Any], strength: Decimal,
                         specified: Decimal, ncr_id: int | None, ncr_reference: str | None,
                         background_tasks: BackgroundTasks | None) -> None:
    recipients = notification_service.recipients_quality(db, ctx.site_team_id, ctx.user_id)
    notification_service.alert(
        db, ctx.site_team_id, "cylinder_result_low",
        "Cylinder result below the specified strength",
        f"The cylinder test for pour {pour.get('reference')} (specimen {test.get('specimen_id')}, "
        f"{test.get('break_age_days')} days) gave {records.dec_str(strength)} MPa, below the specified "
        f"{records.dec_str(specified)} MPa. Please review the result.",
        recipients, ctx.user_id, background_tasks,
    )
    if ncr_id is not None:
        notification_service.alert(
            db, ctx.site_team_id, "non_conformance_raised",
            "Non-conformance raised",
            f"Non-conformance {ncr_reference} was raised against pour {pour.get('reference')} for the low cylinder test. "
            "Please agree a corrective action.",
            recipients, ctx.user_id, background_tasks,
        )


@router.post("/api/pours/{pour_id}/cylinder-tests")
def cast_cylinders(pour_id: int, body: dict[str, Any] = Body(...), ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_roles(ctx, "site_engineer", "quality_engineer")
    require_fields(body, ("cast_date", "specimen_count", "specimen_id", "break_ages", "specified_strength_mpa", "diameter_mm"))
    cast_date = clock.parse_date(body.get("cast_date"), "cast_date")
    clock.refuse_future_date(cast_date, "cast_date")
    specimen_count = records.to_int(body.get("specimen_count"), "specimen_count")
    if specimen_count < 1:
        raise bad_value("specimen_count", "must be one or more")
    specimen_id = require_text(body.get("specimen_id"), "specimen_id")
    break_ages_raw = body.get("break_ages")
    if not isinstance(break_ages_raw, list) or not break_ages_raw:
        raise bad_value("break_ages", "a list of break age days is required")
    break_ages = []
    for value in break_ages_raw:
        age = records.to_int(value, "break_ages")
        if age < 1:
            raise bad_value("break_ages", "each break age must be one day or more")
        if age in break_ages:
            raise bad_value("break_ages", "break ages must be different")
        break_ages.append(age)
    break_ages.sort()
    specified = records.parse_decimal(body.get("specified_strength_mpa"), "specified_strength_mpa")
    if specified <= 0:
        raise bad_value("specified_strength_mpa", "must be more than zero")
    diameter = records.parse_decimal(body.get("diameter_mm"), "diameter_mm")
    if diameter <= 0:
        raise bad_value("diameter_mm", "must be more than zero")
    db = dbmod.ensure_initialized()
    now = clock.now_utc()
    with db.transaction() as t:
        pour = records.get_pour(t, ctx, pour_id)
        state = pour.get("state")
        if state in ("signed_off", "called_off"):
            raise conflict("this pour is closed and takes no new cylinder tests")
        if state != "placed":
            raise conflict("a cylinder set is cast only after placement has been recorded")
        sc = records.team_scope(t, ctx)
        test_ids = []
        ages_by_id: dict[int, int] = {}
        for age in break_ages:
            test_id = sc.insert("cylinder_tests", {
                "pour_id": pour_id,
                "set_ref": specimen_id,
                "specimen_id": specimen_id,
                "specimen_count": specimen_count,
                "break_age_days": age,
                "cast_date": cast_date,
                "specified_strength_mpa": specified,
                "diameter_mm": diameter,
                "state": "cast",
                "created_by": ctx.user_id,
                "created_at": now,
            })
            test_ids.append(int(test_id))
            ages_by_id[int(test_id)] = age
    primary_test = records.get_test(db, ctx, test_ids[0])
    derived = records.derived_test_state(primary_test)
    for tid in test_ids:
        audit_service.log_state(db, ctx.site_team_id, "cylinder_test", tid, "cylinder_test.cast", None, "cast",
                                ctx.user_id, {"pour_id": pour_id, "break_age_days": ages_by_id.get(tid)})
    return {"test_id": test_ids[0], "test_ids": test_ids, "state": derived}


@router.post("/api/cylinder-tests/{test_id}/break-results")
def enter_break_result(test_id: int, background_tasks: BackgroundTasks, body: dict[str, Any] = Body(...),
                       ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_fields(body, ("broken_on", "specimen_id", "load_kn", "crushed_by"))
    broken_on = clock.parse_date(body.get("broken_on"), "broken_on")
    clock.refuse_future_date(broken_on, "broken_on")
    specimen_id = require_text(body.get("specimen_id"), "specimen_id")
    load_kn = records.parse_decimal(body.get("load_kn"), "load_kn")
    if load_kn <= 0:
        raise bad_value("load_kn", "must be more than zero")
    crushed_by = require_text(body.get("crushed_by"), "crushed_by")
    db = dbmod.ensure_initialized()
    ncr_id = None
    ncr_reference = None
    with db.transaction() as t:
        test = records.get_test(t, ctx, test_id)
        stored_state = test.get("state")
        if stored_state == "broken":
            raise conflict("a break result was already entered for this test")
        if stored_state == "written_off":
            raise conflict("this test was written off and takes no result")
        due = records.test_due_date(test)
        if clock.today_site() < due:
            raise bad_value("broken_on", "the break age day has not been reached yet")
        if broken_on < due:
            raise bad_value("broken_on", "a result cannot be dated before the break age day")
        pour = records.get_pour(t, ctx, test.get("pour_id"))
        diameter = test.get("diameter_mm")
        specified = test.get("specified_strength_mpa")
        strength = concrete_math.cylinder_strength(load_kn, diameter)
        passed = strength >= specified
        sc = records.team_scope(t, ctx)
        now = clock.now_utc()
        result_id = sc.insert("cylinder_results", {
            "test_id": test_id,
            "pour_id": test.get("pour_id"),
            "broken_on": broken_on,
            "specimen_id": specimen_id,
            "load_kn": load_kn,
            "diameter_mm": diameter,
            "strength_mpa": strength,
            "passed": passed,
            "crushed_by": crushed_by,
            "entered_by": ctx.user_id,
            "entered_at": now,
        })
        sc.update("cylinder_tests", {"state": "broken", "result_id": int(result_id)}, {"id": test_id})
        if not passed:
            ncr_id, ncr_reference = _create_failed_ncr(t, ctx, pour, test, strength, specified)
    audit_service.log_state(db, ctx.site_team_id, "cylinder_test", test_id, "cylinder_test.broken", "awaited", "broken",
                            ctx.user_id, {"strength_mpa": records.dec_str(strength), "passed": passed,
                                          "ncr_raised": ncr_id is not None})
    if ncr_id is not None:
        audit_service.log_state(db, ctx.site_team_id, "non_conformance", ncr_id, "non_conformance.raised", None, "raised",
                                ctx.user_id, {"cylinder_test_id": test_id, "pour_id": test.get("pour_id")})
    if not passed:
        _send_failure_alerts(db, ctx, pour, test, strength, specified, ncr_id, ncr_reference, background_tasks)
    return {
        "result_id": int(result_id), "test_id": test_id, "strength_mpa": float(strength), "passed": bool(passed),
        "ncr_raised": ncr_id is not None, "state": "broken", "ncr_id": ncr_id,
    }


@router.post("/api/cylinder-tests/{test_id}/write-off")
def write_off_test(test_id: int, body: dict[str, Any] = Body(...), ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_roles(ctx, "quality_engineer")
    require_fields(body, ("reason",))
    reason = require_text(body.get("reason"), "reason")
    db = dbmod.ensure_initialized()
    with db.transaction() as t:
        test = records.get_test(t, ctx, test_id)
        if test.get("state") == "broken":
            raise conflict("a result was already entered for this test")
        if test.get("state") == "written_off":
            raise conflict("this test was already written off")
        due = records.test_due_date(test)
        if clock.today_site() <= due:
            raise conflict("the break age day has not passed yet; the test cannot be written off")
        now = clock.now_utc()
        sc = records.team_scope(t, ctx)
        sc.update("cylinder_tests", {
            "state": "written_off", "written_off_reason": reason,
            "written_off_by": ctx.user_id, "written_off_at": now,
        }, {"id": test_id})
    audit_service.log_state(db, ctx.site_team_id, "cylinder_test", test_id, "cylinder_test.written_off", "awaited",
                            "written_off", ctx.user_id, {"reason": reason})
    return {"test_id": test_id, "state": "written_off"}


@router.post("/api/cylinder-tests/{test_id}/corrections")
def correct_test(test_id: int, background_tasks: BackgroundTasks, body: dict[str, Any] = Body(...),
                 ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_roles(ctx, "site_engineer", "quality_engineer")
    require_fields(body, ("field", "new_value", "reason"))
    field = require_text(body.get("field"), "field")
    if field not in CORRECTABLE_FIELDS:
        raise bad_value("field", f"must be one of {', '.join(CORRECTABLE_FIELDS)}")
    reason = require_text(body.get("reason"), "reason")
    db = dbmod.ensure_initialized()
    lapsed_ids: list[int] = []
    ncr_id = None
    ncr_reference = None
    with db.transaction() as t:
        test = records.get_test(t, ctx, test_id)
        result = records.get_result(t, ctx, test.get("result_id"))
        pour = records.get_pour(t, ctx, test.get("pour_id"))
        if field == "load_kn":
            if result is None:
                raise bad_value("field", "this test has no break result yet")
            new_val: Any = records.parse_decimal(body.get("new_value"), "new_value")
            if new_val <= 0:
                raise bad_value("new_value", "must be more than zero")
            old_val = result.get("load_kn")
        elif field == "diameter_mm":
            new_val = records.parse_decimal(body.get("new_value"), "new_value")
            if new_val <= 0:
                raise bad_value("new_value", "must be more than zero")
            old_val = test.get("diameter_mm")
        elif field == "specified_strength_mpa":
            new_val = records.parse_decimal(body.get("new_value"), "new_value")
            if new_val <= 0:
                raise bad_value("new_value", "must be more than zero")
            old_val = test.get("specified_strength_mpa")
        elif field == "cast_date":
            new_val = clock.parse_date(body.get("new_value"), "new_value")
            clock.refuse_future_date(new_val, "new_value")
            old_val = test.get("cast_date")
            if result is not None and result.get("broken_on") is not None:
                due = clock.add_days(new_val, int(test.get("break_age_days") or 0))
                if result["broken_on"] < due:
                    raise bad_value("new_value", "the break result would fall before the new break age day")
        elif field == "broken_on":
            if result is None:
                raise bad_value("field", "this test has no break result yet")
            new_val = clock.parse_date(body.get("new_value"), "new_value")
            clock.refuse_future_date(new_val, "new_value")
            due = records.test_due_date(test)
            if new_val < due:
                raise bad_value("new_value", "a result cannot be dated before the break age day")
            old_val = result.get("broken_on")
        elif field == "crushed_by":
            if result is None:
                raise bad_value("field", "this test has no break result yet")
            new_val = require_text(body.get("new_value"), "new_value")
            old_val = result.get("crushed_by")
        else:  # specimen_id
            new_val = require_text(body.get("new_value"), "new_value")
            old_val = test.get("specimen_id")
        sc = records.team_scope(t, ctx)
        updates_test: dict[str, Any] = {}
        updates_result: dict[str, Any] = {}
        if field in ("cast_date", "specified_strength_mpa", "diameter_mm", "specimen_id"):
            updates_test[field] = new_val
        if result is not None and field in ("load_kn", "broken_on", "crushed_by", "specimen_id"):
            updates_result[field] = new_val
        new_strength = None
        new_passed = None
        if result is not None:
            load = new_val if field == "load_kn" else result.get("load_kn")
            diameter = new_val if field == "diameter_mm" else (result.get("diameter_mm") or test.get("diameter_mm"))
            specified = new_val if field == "specified_strength_mpa" else test.get("specified_strength_mpa")
            new_strength = concrete_math.cylinder_strength(load, diameter)
            new_passed = new_strength >= specified
            updates_result.update({"strength_mpa": new_strength, "passed": new_passed, "diameter_mm": diameter})
        if updates_test:
            sc.update("cylinder_tests", updates_test, {"id": test_id})
        if updates_result and result is not None:
            sc.update("cylinder_results", updates_result, {"id": result["id"]})
        # A correction lowering a result below specified strength raises at most one NCR for this test.
        if result is not None and new_passed is False:
            existing = sc.read("non_conformances", {"cylinder_test_id": test_id}, limit=1)
            if not existing:
                ncr_id, ncr_reference = _create_failed_ncr(t, ctx, pour, test, new_strength, test.get("specified_strength_mpa") if field != "specified_strength_mpa" else new_val)
        # Lapse clearances resting on a failing or lowered result.
        if result is not None:
            clearances = sc.read("formwork_clearances", {"cylinder_test_id": test_id, "state": "active"})
            for clearance in clearances:
                rested = clearance.get("rested_strength_mpa")
                lowered = (rested is not None and new_strength is not None and new_strength < rested) or new_passed is False
                if not lowered:
                    continue
                now = clock.now_utc()
                sc.update("formwork_clearances", {
                    "state": "lapsed", "lapsed_at": now,
                    "lapse_reason": "the cylinder result it rested on was corrected",
                }, {"id": clearance["id"]})
                sc.update("formwork_parts", {"state": "waiting_for_clearance", "active_clearance_id": None}, {"id": clearance["part_id"]})
                for removal in sc.read("formwork_removals", {"part_id": clearance["part_id"]}):
                    sc.update("formwork_removals", {"lapsed": True}, {"id": removal["id"]})
                lapsed_ids.append(int(clearance["id"]))
    corrections.record_correction(db, ctx.site_team_id, "cylinder_test", test_id, field, old_val, new_val, reason, ctx.user_id)
    if ncr_id is not None:
        audit_service.log_state(db, ctx.site_team_id, "non_conformance", ncr_id, "non_conformance.raised", None, "raised",
                                ctx.user_id, {"cylinder_test_id": test_id, "from_correction": True})
    if ncr_id is not None or new_passed is False:
        _send_failure_alerts(db, ctx, pour, test, new_strength, test.get("specified_strength_mpa"), ncr_id, ncr_reference, background_tasks)
    return {
        "test_id": test_id, "field": field,
        "old_value": corrections.text_value(old_val), "new_value": corrections.text_value(new_val),
        "strength_mpa": float(new_strength) if new_strength is not None else None,
        "passed": bool(new_passed) if new_passed is not None else None,
        "lapsed_clearance_ids": lapsed_ids,
    }


@router.get("/api/cylinder-tests")
def list_tests(
    pour_id: Optional[int] = Query(default=None),
    state: Optional[str] = Query(default=None),
    area: Optional[str] = Query(default=None),
    from_date: Optional[str] = Query(default=None),
    to_date: Optional[str] = Query(default=None),
    reference: Optional[str] = Query(default=None),
    ctx: Context = Depends(get_context),
) -> dict[str, Any]:
    if state is not None and state not in TEST_STATES:
        raise bad_value("state", f"must be one of {', '.join(TEST_STATES)}")
    start = clock.parse_date(from_date, "from_date") if from_date else None
    end = clock.parse_date(to_date, "to_date") if to_date else None
    if start and end and end < start:
        raise bad_value("to_date", "the end date cannot be before the start date")
    db = dbmod.ensure_initialized()
    sc = records.team_scope(db, ctx)
    pours = {p["id"]: p for p in sc.read("pours")}
    today = clock.today_site()
    out = []
    for t in sc.read("cylinder_tests", order="id"):
        pour = pours.get(t.get("pour_id"))
        summary = records.test_summary(db, ctx.site_team_id, t, today, pour)
        if pour_id is not None and t.get("pour_id") != pour_id:
            continue
        if state and summary["state"] != state:
            continue
        if area and area.lower() not in ((pour or {}).get("area_element") or "").lower():
            continue
        if reference and reference.lower() not in ((pour or {}).get("reference") or "").lower():
            continue
        cast_day = t.get("cast_date")
        if start and (cast_day is None or cast_day < start):
            continue
        if end and (cast_day is None or cast_day > end):
            continue
        out.append(summary)
    return {"tests": out, "count": len(out)}
