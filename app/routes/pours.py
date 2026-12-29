"""The pour register: plan, read, remove untouched planned, call off, place, sign off and correct."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query

from .. import clock
from .. import db as dbmod
from ..adapters import governance_gate as gate_adapter
from ..errors import bad_value, conflict, forbidden, missing, not_found, require_fields, require_text
from ..security import Context, get_context, require_roles, role_allowed
from ..services import audit_service, corrections, records

router = APIRouter()

POUR_STATES = ("planned", "inspection_requested", "inspected", "placed", "signed_off", "called_off")
CORRECTABLE_FIELDS = (
    "reference", "area_element", "planned_date", "mix_grade", "expected_volume_m3",
    "temp_min_c", "temp_max_c", "temp_exceed_minutes", "curing_period_days",
    "volume_placed_m3", "placement_method", "docket_numbers",
    "placement_started_at", "placement_ended_at",
)
LAPSE_FIELDS = ("mix_grade", "volume_placed_m3", "placement_started_at", "placement_ended_at")


def _opt_decimal(value: Any, field: str, *, allow_negative: bool = False) -> Optional[Decimal]:
    if value is None:
        return None
    return records.parse_decimal(value, field, allow_negative=allow_negative)


def _opt_int(value: Any, field: str) -> Optional[int]:
    if value is None:
        return None
    number = records.to_int(value, field)
    if number < 0:
        raise bad_value(field, "must be zero or more")
    return number


@router.post("/api/pours")
def plan_pour(body: dict[str, Any] = Body(...), ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_roles(ctx, "site_engineer")
    require_fields(body, ("reference", "area_element", "planned_date", "mix_grade"))
    reference = require_text(body.get("reference"), "reference")
    area_element = require_text(body.get("area_element"), "area_element")
    planned_date = clock.parse_date(body.get("planned_date"), "planned_date")
    mix_grade = require_text(body.get("mix_grade"), "mix_grade")
    expected = _opt_decimal(body.get("expected_volume_m3"), "expected_volume_m3")
    temp_min = _opt_decimal(body.get("temp_min_c"), "temp_min_c", allow_negative=True)
    temp_max = _opt_decimal(body.get("temp_max_c"), "temp_max_c", allow_negative=True)
    if temp_min is not None and temp_max is not None and temp_min > temp_max:
        raise bad_value("temp_min_c", "the lowest permitted temperature cannot be above the highest")
    exceed = _opt_int(body.get("temp_exceed_minutes"), "temp_exceed_minutes")
    curing = _opt_int(body.get("curing_period_days"), "curing_period_days")
    db = dbmod.ensure_initialized()
    try:
        with db.transaction() as t:
            sc = records.team_scope(t, ctx)
            if sc.read("pours", {"reference": reference}, limit=1):
                raise bad_value("reference", "another pour of this site team already uses this reference")
            now = clock.now_utc()
            pour_id = sc.insert("pours", {
                "reference": reference,
                "area_element": area_element,
                "planned_date": planned_date,
                "mix_grade": mix_grade,
                "expected_volume_m3": expected,
                "temp_min_c": temp_min,
                "temp_max_c": temp_max,
                "temp_exceed_minutes": exceed,
                "curing_period_days": curing,
                "state": "planned",
                "signoff_lapsed": False,
                "created_by": ctx.user_id,
                "created_at": now,
                "updated_at": now,
            })
    except dbmod.Refused as exc:
        raise bad_value("reference", str(exc))
    audit_service.log_state(db, ctx.site_team_id, "pour", pour_id, "pour.planned", None, "planned", ctx.user_id,
                            {"reference": reference, "area_element": area_element})
    return {"pour_id": pour_id, "reference": reference, "state": "planned"}


@router.get("/api/pours")
def list_pours(
    area: Optional[str] = Query(default=None),
    from_date: Optional[str] = Query(default=None),
    to_date: Optional[str] = Query(default=None),
    state: Optional[str] = Query(default=None),
    reference: Optional[str] = Query(default=None),
    ctx: Context = Depends(get_context),
) -> dict[str, Any]:
    if state is not None and state not in POUR_STATES:
        raise bad_value("state", f"must be one of {', '.join(POUR_STATES)}")
    start = clock.parse_date(from_date, "from_date") if from_date else None
    end = clock.parse_date(to_date, "to_date") if to_date else None
    if start and end and end < start:
        raise bad_value("to_date", "the end date cannot be before the start date")
    db = dbmod.ensure_initialized()
    sc = records.team_scope(db, ctx)
    today = clock.today_site()
    rows = sc.read("pours", order="-id")
    out = []
    for p in rows:
        if area and area.lower() not in (p.get("area_element") or "").lower():
            continue
        if reference and reference.lower() not in (p.get("reference") or "").lower():
            continue
        if state and p.get("state") != state:
            continue
        day = p.get("planned_date")
        if start and (day is None or day < start):
            continue
        if end and (day is None or day > end):
            continue
        out.append(records.pour_summary(db, ctx.site_team_id, p, today))
    return {"pours": out, "count": len(out)}


@router.get("/api/pours/{pour_id}")
def read_pour(pour_id: int, ctx: Context = Depends(get_context)) -> dict[str, Any]:
    db = dbmod.ensure_initialized()
    pour = records.get_pour(db, ctx, pour_id)
    return records.pour_detail(db, ctx, pour)


@router.delete("/api/pours/{pour_id}")
def remove_pour(pour_id: int, ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_roles(ctx, "site_engineer")
    db = dbmod.ensure_initialized()
    with db.transaction() as t:
        pour = records.get_pour(t, ctx, pour_id)
        if pour.get("state") != "planned":
            raise conflict("only a planned pour with nothing resting on it can be removed")
        sc = records.team_scope(t, ctx)
        rests = (
            sc.count("inspection_requests", {"pour_id": pour_id})
            + sc.count("temperature_readings", {"pour_id": pour_id})
            + sc.count("cylinder_tests", {"pour_id": pour_id})
            + sc.count("non_conformances", {"pour_id": pour_id})
            + sc.count("formwork_parts", {"pour_id": pour_id})
            + sc.count("evidence_files", {"record_type": "pour", "record_id": pour_id})
        )
        if rests:
            raise conflict("this pour has records resting on it and cannot be removed")
        sc.delete("pours", {"id": pour_id})
    audit_service.log_event(ctx.site_team_id, ctx.user_id, "pour.removed", resource_type="pour", resource_id=pour_id,
                            details={"reference": pour.get("reference")})
    return {"removed": True}


@router.post("/api/pours/{pour_id}/call-off")
def call_off(pour_id: int, body: dict[str, Any] = Body(...), ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_roles(ctx, "site_supervisor")
    require_fields(body, ("reason",))
    reason = require_text(body.get("reason"), "reason")
    db = dbmod.ensure_initialized()
    with db.transaction() as t:
        pour = records.get_pour(t, ctx, pour_id)
        state = pour.get("state")
        if state in ("placed", "signed_off", "called_off"):
            raise conflict("a pour already placed or closed is not called off")
        if state not in ("planned", "inspection_requested", "inspected"):
            raise conflict("this pour cannot be called off now")
        sc = records.team_scope(t, ctx)
        sc.update("pours", {
            "state": "called_off", "called_off_reason": reason, "called_off_by": ctx.user_id,
            "updated_at": clock.now_utc(),
        }, {"id": pour_id})
    audit_service.log_state(db, ctx.site_team_id, "pour", pour_id, "pour.called_off", state, "called_off", ctx.user_id,
                            {"reason": reason})
    return {"pour_id": pour_id, "state": "called_off"}


@router.post("/api/pours/{pour_id}/placement")
def record_placement(pour_id: int, body: dict[str, Any] = Body(...), ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_roles(ctx, "site_supervisor")
    require_fields(body, ("mix_grade", "volume_placed_m3", "placement_method", "docket_numbers"))
    mix_grade = require_text(body.get("mix_grade"), "mix_grade")
    volume = records.parse_decimal(body.get("volume_placed_m3"), "volume_placed_m3")
    method = require_text(body.get("placement_method"), "placement_method")
    dockets = require_text(body.get("docket_numbers"), "docket_numbers")
    now = clock.now_utc()
    started = clock.parse_datetime(body.get("placement_started_at"), "placement_started_at") if body.get("placement_started_at") is not None else now
    ended = clock.parse_datetime(body.get("placement_ended_at"), "placement_ended_at") if body.get("placement_ended_at") is not None else None
    if started > now:
        raise bad_value("placement_started_at", "placement cannot be dated in the future")
    if ended is not None and ended > now:
        raise bad_value("placement_ended_at", "placement cannot be dated in the future")
    if ended is not None and ended < started:
        raise bad_value("placement_ended_at", "placement cannot end before it started")
    db = dbmod.ensure_initialized()
    with db.transaction() as t:
        pour = records.get_pour(t, ctx, pour_id)
        state = pour.get("state")
        if state == "placed" or state == "signed_off":
            raise conflict("placement was already recorded for this pour")
        if state == "called_off":
            raise conflict("this pour was called off")
        if state != "inspected":
            raise conflict("a pour can be placed only after an inspection request for it was approved")
        sc = records.team_scope(t, ctx)
        reqs = sc.read("inspection_requests", {"pour_id": pour_id}, order="-id")
        if not reqs:
            raise conflict("no inspection request is recorded for this pour")
        newest = reqs[0]
        if newest.get("state") != "approved":
            raise conflict("the newest inspection request for this pour is not approved")
        if newest.get("requested_at") is not None and clock.to_site(newest["requested_at"]) > clock.to_site(started):
            raise bad_value("placement_started_at", "the inspection request was raised after placement began")
        if newest.get("answered_at") is not None and clock.to_site(newest["answered_at"]) > clock.to_site(started):
            raise bad_value("placement_started_at", "placement cannot start before the inspection was approved")
        if not newest.get("solo_actor"):
            gate_adapter.require_approved(ctx.site_team_id, newest["id"])
        sc.update("pours", {
            "state": "placed",
            "mix_grade": mix_grade,
            "volume_placed_m3": volume,
            "placement_started_at": started,
            "placement_ended_at": ended,
            "placement_method": method,
            "docket_numbers": dockets,
            "placed_by": ctx.user_id,
            "signoff_by": None,
            "signoff_at": None,
            "signoff_lapsed": False,
            "updated_at": now,
        }, {"id": pour_id})
    audit_service.log_state(db, ctx.site_team_id, "pour", pour_id, "pour.placed", state, "placed", ctx.user_id,
                            {"mix_grade": mix_grade, "volume_placed_m3": records.dec_str(volume),
                             "placement_started_at": clock.iso_site(started)})
    return {
        "pour_id": pour_id, "state": "placed",
        "placement_started_at": clock.iso_site(started),
        "volume_placed_m3": float(volume),
    }


@router.post("/api/pours/{pour_id}/signoff")
def sign_off(pour_id: int, ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_roles(ctx, "site_supervisor")
    db = dbmod.ensure_initialized()
    solo_actor = False
    with db.transaction() as t:
        pour = records.get_pour(t, ctx, pour_id)
        state = pour.get("state")
        if state not in ("placed", "signed_off"):
            raise conflict("only a placed pour can be signed off")
        if state == "signed_off" and not pour.get("signoff_lapsed"):
            raise conflict("this pour is already signed off")
        missing_parts = []
        if pour.get("placement_started_at") is None:
            missing_parts.append("placement day")
        if pour.get("volume_placed_m3") is None:
            missing_parts.append("volume placed")
        if not pour.get("mix_grade"):
            missing_parts.append("mix grade")
        sc = records.team_scope(t, ctx)
        readings = sc.read("temperature_readings", {"pour_id": pour_id})
        if not readings:
            missing_parts.append("placement temperature readings")
        if missing_parts:
            raise bad_value("signoff", "cannot sign off until recorded: " + ", ".join(missing_parts))
        placer = pour.get("placed_by")
        other_supervisors = records.other_role_holders(t, ctx.site_team_id, "site_supervisor", ctx.user_id)
        if ctx.user_id == placer:
            if other_supervisors:
                raise conflict("another supervisor must sign off a pour they did not place")
            solo_actor = True
        else:
            if not role_allowed(ctx, "site_supervisor") and other_supervisors:
                raise forbidden("this needs the role site_supervisor")
            solo_actor = False if role_allowed(ctx, "site_supervisor") else True
        now = clock.now_utc()
        sc.update("pours", {
            "state": "signed_off", "signoff_by": ctx.user_id, "signoff_at": now,
            "signoff_lapsed": False, "updated_at": now,
        }, {"id": pour_id})
    audit_service.log_state(db, ctx.site_team_id, "pour", pour_id, "pour.signed_off", state, "signed_off", ctx.user_id,
                            {"solo_actor": solo_actor})
    return {
        "pour_id": pour_id, "state": "signed_off", "signoff_by": ctx.user_id,
        "solo_actor": solo_actor, "signoff_lapsed": False,
    }


def _corrected_value(field: str, new_value: Any, pour: dict[str, Any]) -> Any:
    if field == "reference":
        return require_text(new_value, "new_value")
    if field in ("area_element", "mix_grade", "placement_method", "docket_numbers"):
        return require_text(new_value, "new_value")
    if field == "planned_date":
        return clock.parse_date(new_value, "new_value")
    if field in ("expected_volume_m3", "volume_placed_m3"):
        return records.parse_decimal(new_value, "new_value")
    if field in ("temp_min_c", "temp_max_c"):
        return records.parse_decimal(new_value, "new_value", allow_negative=True)
    if field in ("temp_exceed_minutes", "curing_period_days"):
        number = records.to_int(new_value, "new_value")
        if number < 0:
            raise bad_value("new_value", "must be zero or more")
        return number
    if field in ("placement_started_at", "placement_ended_at"):
        parsed = clock.parse_datetime(new_value, "new_value")
        clock.refuse_future_datetime(parsed, "new_value")
        return parsed
    raise bad_value("field", f"must be one of {', '.join(CORRECTABLE_FIELDS)}")


@router.post("/api/pours/{pour_id}/corrections")
def correct_pour(pour_id: int, body: dict[str, Any] = Body(...), ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_fields(body, ("field", "new_value", "reason"))
    field = require_text(body.get("field"), "field")
    if field not in CORRECTABLE_FIELDS:
        raise bad_value("field", f"must be one of {', '.join(CORRECTABLE_FIELDS)}")
    reason = require_text(body.get("reason"), "reason")
    db = dbmod.ensure_initialized()
    with db.transaction() as t:
        pour = records.get_pour(t, ctx, pour_id)
        closed = records.pour_is_closed(pour)
        if closed and ctx.role not in ("quality_engineer", "administrator"):
            raise forbidden("a closed pour may be corrected only by a quality engineer or administrator")
        new_val = _corrected_value(field, body.get("new_value"), pour)
        if field == "reference":
            sc = records.team_scope(t, ctx)
            clash = [p for p in sc.read("pours", {"reference": new_val}) if p["id"] != pour_id]
            if clash:
                raise bad_value("reference", "another pour of this site team already uses this reference")
        if field == "temp_min_c":
            max_c = pour.get("temp_max_c")
            if max_c is not None and new_val > max_c:
                raise bad_value("new_value", "the lowest permitted temperature cannot be above the highest")
        if field == "temp_max_c":
            min_c = pour.get("temp_min_c")
            if min_c is not None and new_val < min_c:
                raise bad_value("new_value", "the highest permitted temperature cannot be below the lowest")
        if field in ("placement_started_at", "placement_ended_at"):
            current_start = pour.get("placement_started_at")
            current_end = pour.get("placement_ended_at")
            start_val = new_val if field == "placement_started_at" else current_start
            end_val = new_val if field == "placement_ended_at" else current_end
            if start_val is not None and end_val is not None and clock.to_site(end_val) < clock.to_site(start_val):
                raise bad_value("new_value", "placement cannot end before it started")
        old_val = pour.get(field)
        lapsed = bool(closed and pour.get("state") == "signed_off" and field in LAPSE_FIELDS)
        updates: dict[str, Any] = {field: new_val, "updated_at": clock.now_utc()}
        if lapsed:
            updates["signoff_lapsed"] = True
        sc = records.team_scope(t, ctx)
        try:
            sc.update("pours", updates, {"id": pour_id})
        except dbmod.Refused as exc:
            raise bad_value("reference", str(exc))
    corrections.record_correction(db, ctx.site_team_id, "pour", pour_id, field, old_val, new_val, reason, ctx.user_id)
    return {
        "pour_id": pour_id, "field": field,
        "old_value": corrections.text_value(old_val), "new_value": corrections.text_value(new_val),
        "signoff_lapsed": lapsed,
    }
