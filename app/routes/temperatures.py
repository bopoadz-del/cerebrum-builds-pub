"""Temperature readings: record for a placed pour, flag out-of-limit at once, correct with a reason."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Body, Depends

from .. import clock
from .. import db as dbmod
from ..errors import bad_value, conflict, forbidden, require_fields, require_text
from ..security import Context, get_context, require_roles
from ..services import audit_service, corrections, notification_service, records

router = APIRouter()

CORRECTABLE_FIELDS = ("taken_at", "position", "concrete_temp_c", "ambient_temp_c")


def _judge(pour: dict[str, Any], concrete: Decimal) -> tuple[bool, bool]:
    low = pour.get("temp_min_c")
    high = pour.get("temp_max_c")
    judged = low is not None or high is not None
    if not judged:
        return False, False
    outside = (low is not None and concrete < low) or (high is not None and concrete > high)
    return True, bool(outside)


def _beyond_allowance(pour: dict[str, Any], readings: list[dict[str, Any]], taken_at: Any, flagged: bool) -> bool:
    if not flagged:
        return False
    allowed = pour.get("temp_exceed_minutes")
    if allowed is None:
        return False
    if int(allowed) <= 0:
        return True
    outside_times = [clock.to_site(taken_at)]
    for r in sorted(readings, key=lambda x: (x.get("taken_at"), x.get("id")), reverse=True):
        if not r.get("judged") or not r.get("flagged"):
            break
        if clock.to_site(r.get("taken_at")) <= outside_times[-1]:
            outside_times.append(clock.to_site(r.get("taken_at")))
        else:
            break
    first = min(outside_times)
    last = max(outside_times)
    minutes = (last - first).total_seconds() / 60.0
    return minutes >= float(allowed)


@router.post("/api/pours/{pour_id}/temperature-readings")
def record_reading(pour_id: int, background_tasks: BackgroundTasks, body: dict[str, Any] = Body(...),
                   ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_roles(ctx, "site_engineer")
    require_fields(body, ("taken_at", "position", "concrete_temp_c", "ambient_temp_c"))
    taken_at = clock.parse_datetime(body.get("taken_at"), "taken_at")
    clock.refuse_future_datetime(taken_at, "taken_at")
    position = require_text(body.get("position"), "position")
    concrete = records.parse_decimal(body.get("concrete_temp_c"), "concrete_temp_c", allow_negative=True)
    ambient = records.parse_decimal(body.get("ambient_temp_c"), "ambient_temp_c", allow_negative=True)
    db = dbmod.ensure_initialized()
    with db.transaction() as t:
        pour = records.get_pour(t, ctx, pour_id)
        state = pour.get("state")
        if state in ("signed_off", "called_off"):
            raise conflict("this pour is closed and takes no new temperature readings")
        if state != "placed":
            raise conflict("a temperature reading is entered only after placement has begun")
        judged, flagged = _judge(pour, concrete)
        sc = records.team_scope(t, ctx)
        existing = sc.read("temperature_readings", {"pour_id": pour_id})
        beyond = _beyond_allowance(pour, existing, taken_at, flagged)
        now = clock.now_utc()
        reading_id = sc.insert("temperature_readings", {
            "pour_id": pour_id,
            "taken_at": taken_at,
            "position": position,
            "concrete_temp_c": concrete,
            "ambient_temp_c": ambient,
            "state": "recorded",
            "flagged": flagged,
            "judged": judged,
            "beyond_allowance": beyond,
            "recorded_by": ctx.user_id,
            "recorded_at": now,
        })
    audit_service.log_state(db, ctx.site_team_id, "temperature_reading", reading_id, "temperature_reading.recorded",
                            None, "recorded", ctx.user_id,
                            {"pour_id": pour_id, "concrete_temp_c": records.dec_str(concrete),
                             "ambient_temp_c": records.dec_str(ambient), "position": position,
                             "flagged": flagged, "judged": judged, "beyond_allowance": beyond})
    if not judged:
        message = "No temperature limits are set for this pour; the reading is shown unjudged."
    elif flagged:
        message = "Reading is outside the pour limits" + (" and beyond the allowed excursion" if beyond else "") + "."
    else:
        message = "Reading is within the pour limits."
    if flagged:
        recipients = notification_service.recipients_temperature(db, ctx.site_team_id, ctx.user_id)
        notification_service.alert(
            db, ctx.site_team_id, "temperature_out_of_limit",
            "Temperature reading outside the pour limits",
            f"A concrete temperature reading of {records.dec_str(concrete)} C was recorded for pour "
            f"{pour.get('reference')} at {position}" + (" and is beyond the allowed excursion" if beyond else "")
            + ". Please review the pour temperatures.",
            recipients, ctx.user_id, background_tasks,
        )
    return {"reading_id": reading_id, "flagged": flagged, "judged": judged, "message": message,
            "beyond_allowance": beyond}


@router.post("/api/temperature-readings/{reading_id}/corrections")
def correct_reading(reading_id: int, body: dict[str, Any] = Body(...), ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_roles(ctx, "site_engineer", "quality_engineer")
    require_fields(body, ("field", "new_value", "reason"))
    field = require_text(body.get("field"), "field")
    if field not in CORRECTABLE_FIELDS:
        raise bad_value("field", f"must be one of {', '.join(CORRECTABLE_FIELDS)}")
    reason = require_text(body.get("reason"), "reason")
    db = dbmod.ensure_initialized()
    with db.transaction() as t:
        reading = records.get_reading(t, ctx, reading_id)
        pour = records.get_pour(t, ctx, reading.get("pour_id"))
        if field == "taken_at":
            new_val: Any = clock.parse_datetime(body.get("new_value"), "new_value")
            clock.refuse_future_datetime(new_val, "new_value")
        elif field == "position":
            new_val = require_text(body.get("new_value"), "new_value")
        else:
            new_val = records.parse_decimal(body.get("new_value"), "new_value", allow_negative=True)
        old_val = reading.get(field)
        concrete = new_val if field == "concrete_temp_c" else reading.get("concrete_temp_c")
        judged, flagged = _judge(pour, concrete)
        sc = records.team_scope(t, ctx)
        others = [r for r in sc.read("temperature_readings", {"pour_id": reading.get("pour_id")}) if r["id"] != reading_id]
        taken = new_val if field == "taken_at" else reading.get("taken_at")
        beyond = _beyond_allowance(pour, others, taken, flagged)
        signoff_lapsed = bool(pour.get("state") == "signed_off")
        sc.update("temperature_readings", {
            field: new_val, "state": "corrected", "judged": judged, "flagged": flagged, "beyond_allowance": beyond,
        }, {"id": reading_id})
        if signoff_lapsed:
            sc.update("pours", {"signoff_lapsed": True, "updated_at": clock.now_utc()}, {"id": pour["id"]})
    corrections.record_correction(db, ctx.site_team_id, "temperature_reading", reading_id, field, old_val, new_val,
                                  reason, ctx.user_id)
    return {
        "reading_id": reading_id, "field": field,
        "old_value": corrections.text_value(old_val), "new_value": corrections.text_value(new_val),
        "flagged": flagged, "judged": judged, "signoff_lapsed": signoff_lapsed,
    }
