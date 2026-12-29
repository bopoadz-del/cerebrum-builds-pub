"""Pre-pour inspection requests: raise, answer once, withdraw, list and correct."""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, BackgroundTasks, Body, Depends, Query

from .. import clock
from .. import db as dbmod
from ..adapters import governance_gate as gate_adapter
from ..errors import bad_value, conflict, forbidden, not_found, require_fields, require_text
from ..security import Context, get_context, require_roles, role_allowed
from ..services import audit_service, corrections, notification_service, records

router = APIRouter()

REQUEST_STATES = ("requested", "approved", "refused", "withdrawn")
CORRECTABLE_FIELDS = ("area_element", "needed_at", "checks_description", "refusal_reason")


@router.post("/api/pours/{pour_id}/inspection-requests")
def raise_request(pour_id: int, background_tasks: BackgroundTasks, body: dict[str, Any] = Body(...),
                  ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_roles(ctx, "site_engineer")
    require_fields(body, ("area_element", "needed_at", "checks_description"))
    area_element = require_text(body.get("area_element"), "area_element")
    needed_at = clock.parse_datetime(body.get("needed_at"), "needed_at")
    checks = require_text(body.get("checks_description"), "checks_description")
    db = dbmod.ensure_initialized()
    with db.transaction() as t:
        pour = records.get_pour(t, ctx, pour_id)
        state = pour.get("state")
        if state in ("placed", "signed_off", "called_off"):
            raise conflict("an inspection request cannot be raised for a pour already placed or closed")
        sc = records.team_scope(t, ctx)
        now = clock.now_utc()
        request_id = sc.insert("inspection_requests", {
            "pour_id": pour_id,
            "area_element": area_element,
            "needed_at": needed_at,
            "checks_description": checks,
            "state": "requested",
            "requested_by": ctx.user_id,
            "requested_at": now,
            "solo_actor": False,
        })
        gate_id = gate_adapter.create_request(
            ctx.site_team_id, request_id, ctx.user_id,
            details={"pour_reference": pour.get("reference"), "area_element": area_element},
        )
        sc.update("inspection_requests", {"gate_request_id": gate_id}, {"id": request_id})
        if state == "planned":
            sc.update("pours", {"state": "inspection_requested", "updated_at": now}, {"id": pour_id})
    audit_service.log_state(db, ctx.site_team_id, "inspection_request", request_id, "inspection_request.raised",
                            None, "requested", ctx.user_id,
                            {"pour_id": pour_id, "area_element": area_element, "needed_at": clock.iso_site(needed_at)})
    if state == "planned":
        audit_service.log_state(db, ctx.site_team_id, "pour", pour_id, "pour.inspection_requested",
                                "planned", "inspection_requested", ctx.user_id, {"request_id": request_id})
    recipients = notification_service.recipients_inspectors(db, ctx.site_team_id, ctx.user_id)
    notification_service.alert(
        db, ctx.site_team_id, "inspection_request_waiting",
        "Inspection request waiting for an answer",
        f"An inspection request for pour {pour.get('reference')} ({area_element}) is waiting for an answer. "
        "Please sign in to the site team platform to review it.",
        recipients, ctx.user_id, background_tasks,
    )
    if state == "planned":
        pass
    return {"request_id": request_id, "state": "requested"}


@router.post("/api/inspection-requests/{request_id}/answer")
def answer_request(request_id: int, background_tasks: BackgroundTasks, body: dict[str, Any] = Body(...),
                   ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_fields(body, ("decision",))
    decision = require_text(body.get("decision"), "decision")
    if decision not in ("approved", "refused"):
        raise bad_value("decision", "must be approved or refused")
    refusal_reason = None
    if decision == "refused":
        refusal_reason = require_text(body.get("refusal_reason"), "refusal_reason")
    db = dbmod.ensure_initialized()
    solo_actor = False
    with db.transaction() as t:
        request = records.get_request(t, ctx, request_id)
        if request.get("state") != "requested":
            raise conflict("this inspection request has already been answered or withdrawn")
        pour = records.get_pour(t, ctx, request.get("pour_id"))
        if pour.get("state") in ("placed", "signed_off", "called_off"):
            raise conflict("this pour is already placed or closed")
        other_inspectors = records.other_role_holders(t, ctx.site_team_id, "inspector", ctx.user_id)
        if not role_allowed(ctx, "inspector"):
            raise forbidden("this needs the role inspector")
        if ctx.user_id == request.get("requested_by"):
            if other_inspectors:
                raise conflict("another inspector must answer a request raised by this person")
            solo_actor = True
        gate_id = request.get("gate_request_id")
        if not solo_actor:
            if decision == "approved":
                gate_adapter.approve(ctx.site_team_id, request_id, ctx.user_id, gate_id)
            else:
                gate_adapter.reject(ctx.site_team_id, request_id, ctx.user_id, refusal_reason or "", gate_id)
        sc = records.team_scope(t, ctx)
        now = clock.now_utc()
        updates: dict[str, Any] = {
            "state": decision, "answered_by": ctx.user_id, "answered_at": now, "solo_actor": solo_actor,
        }
        if decision == "refused":
            updates["refusal_reason"] = refusal_reason
        sc.update("inspection_requests", updates, {"id": request_id})
        pour_from = pour.get("state")
        if decision == "approved" and pour_from in ("planned", "inspection_requested"):
            sc.update("pours", {"state": "inspected", "updated_at": now}, {"id": pour.get("id")})
        poured_id = pour.get("id")
    audit_service.log_state(db, ctx.site_team_id, "inspection_request", request_id,
                            f"inspection_request.{decision}", "requested", decision, ctx.user_id,
                            {"solo_actor": solo_actor, "refusal_reason": refusal_reason})
    if decision == "approved" and pour_from in ("planned", "inspection_requested"):
        audit_service.log_state(db, ctx.site_team_id, "pour", poured_id, "pour.inspected", pour_from, "inspected",
                                ctx.user_id, {"request_id": request_id})
    if decision == "refused":
        recipients = notification_service.recipients_refused(db, ctx.site_team_id, request.get("requested_by"))
        notification_service.alert(
            db, ctx.site_team_id, "inspection_request_refused",
            "Inspection request refused",
            f"The inspection request for pour {pour.get('reference')} ({request.get('area_element')}) was refused: "
            f"{refusal_reason}. Raise a fresh inspection request when the work is ready.",
            recipients, ctx.user_id, background_tasks,
        )
    answered = clock.now_utc()
    return {
        "request_id": request_id, "state": decision, "answered_by": ctx.user_id,
        "answered_at": clock.iso_site(answered), "solo_actor": solo_actor,
    }


@router.post("/api/inspection-requests/{request_id}/withdraw")
def withdraw_request(request_id: int, body: dict[str, Any] = Body(...), ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_fields(body, ("reason",))
    reason = require_text(body.get("reason"), "reason")
    db = dbmod.ensure_initialized()
    with db.transaction() as t:
        request = records.get_request(t, ctx, request_id)
        if ctx.user_id != request.get("requested_by") and not ctx.is_administrator:
            raise forbidden("only the person who raised the request or an administrator may withdraw it")
        if request.get("state") != "requested":
            raise conflict("only a still-requested inspection may be withdrawn")
        pour = records.get_pour(t, ctx, request.get("pour_id"))
        if pour.get("state") in ("placed", "signed_off"):
            raise conflict("this pour is already placed or closed")
        now = clock.now_utc()
        sc = records.team_scope(t, ctx)
        sc.update("inspection_requests", {
            "state": "withdrawn", "withdrawn_by": ctx.user_id, "withdrawn_at": now, "withdraw_reason": reason,
        }, {"id": request_id})
    audit_service.log_state(db, ctx.site_team_id, "inspection_request", request_id, "inspection_request.withdrawn",
                            "requested", "withdrawn", ctx.user_id, {"reason": reason})
    return {"request_id": request_id, "state": "withdrawn"}


@router.get("/api/inspection-requests")
def list_requests(
    pour_id: Optional[int] = Query(default=None),
    state: Optional[str] = Query(default=None),
    overdue: Optional[bool] = Query(default=None),
    area: Optional[str] = Query(default=None),
    from_date: Optional[str] = Query(default=None),
    to_date: Optional[str] = Query(default=None),
    reference: Optional[str] = Query(default=None),
    ctx: Context = Depends(get_context),
) -> dict[str, Any]:
    if state is not None and state not in REQUEST_STATES:
        raise bad_value("state", f"must be one of {', '.join(REQUEST_STATES)}")
    start = clock.parse_date(from_date, "from_date") if from_date else None
    end = clock.parse_date(to_date, "to_date") if to_date else None
    if start and end and end < start:
        raise bad_value("to_date", "the end date cannot be before the start date")
    db = dbmod.ensure_initialized()
    sc = records.team_scope(db, ctx)
    pours = {p["id"]: p for p in sc.read("pours")}
    today = clock.today_site()
    rows = sc.read("inspection_requests", order="-id")
    out = []
    for r in rows:
        pour = pours.get(r.get("pour_id"))
        if pour_id is not None and r.get("pour_id") != pour_id:
            continue
        if state and r.get("state") != state:
            continue
        if area:
            if area.lower() not in ((r.get("area_element") or "") + " " + ((pour or {}).get("area_element") or "")).lower():
                continue
        if reference and reference.lower() not in ((pour or {}).get("reference") or "").lower():
            continue
        day = clock.date_site(r.get("needed_at"))
        if start and (day is None or day < start):
            continue
        if end and (day is None or day > end):
            continue
        is_overdue = records.request_overdue(r, pour or {}, today)
        if overdue is not None and is_overdue != overdue:
            continue
        out.append(records.request_summary(r, pour, today))
    return {"requests": out, "count": len(out)}


@router.post("/api/inspection-requests/{request_id}/corrections")
def correct_request(request_id: int, body: dict[str, Any] = Body(...), ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_fields(body, ("field", "new_value", "reason"))
    field = require_text(body.get("field"), "field")
    if field not in CORRECTABLE_FIELDS:
        raise bad_value("field", f"must be one of {', '.join(CORRECTABLE_FIELDS)}")
    reason = require_text(body.get("reason"), "reason")
    db = dbmod.ensure_initialized()
    with db.transaction() as t:
        request = records.get_request(t, ctx, request_id)
        if request.get("state") != "requested" and ctx.role not in ("quality_engineer", "administrator"):
            raise forbidden("a decided inspection request may be corrected only by a quality engineer or administrator")
        if field == "area_element":
            new_val: Any = require_text(body.get("new_value"), "new_value")
        elif field == "checks_description":
            new_val = require_text(body.get("new_value"), "new_value")
        elif field == "needed_at":
            new_val = clock.parse_datetime(body.get("new_value"), "new_value")
        else:
            if request.get("state") != "refused" and not request.get("refusal_reason"):
                raise bad_value("field", "refusal_reason belongs to a refused request")
            new_val = require_text(body.get("new_value"), "new_value")
        old_val = request.get(field)
        sc = records.team_scope(t, ctx)
        sc.update("inspection_requests", {field: new_val}, {"id": request_id})
    corrections.record_correction(db, ctx.site_team_id, "inspection_request", request_id, field, old_val, new_val,
                                  reason, ctx.user_id)
    return {
        "request_id": request_id, "field": field,
        "old_value": corrections.text_value(old_val), "new_value": corrections.text_value(new_val),
    }
