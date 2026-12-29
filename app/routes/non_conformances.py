"""Non-conformances: raise, agree action, close with an active image, accept by quality role, list, correct."""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, BackgroundTasks, Body, Depends, Query

from .. import clock
from .. import db as dbmod
from ..errors import bad_value, conflict, forbidden, not_found, require_fields, require_text
from ..security import Context, active_members, get_context, require_administrator, require_roles
from ..services import audit_service, corrections, evidence_service, notification_service, records

router = APIRouter()

NCR_STATES = ("raised", "action_agreed", "closed", "accepted")
CORRECTABLE_FIELDS = ("description", "location", "found_at", "prior_ncr_reference", "corrective_action", "action_taken", "close_note", "acceptance_reason")


@router.post("/api/non-conformances")
def raise_ncr(background_tasks: BackgroundTasks, body: dict[str, Any] = Body(...),
              ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_fields(body, ("pour_id", "description", "location", "found_at"))
    pour_id = records.to_int(body.get("pour_id"), "pour_id")
    description = require_text(body.get("description"), "description")
    location = require_text(body.get("location"), "location")
    found_at = clock.parse_datetime(body.get("found_at"), "found_at")
    clock.refuse_future_datetime(found_at, "found_at")
    inspection_request_id = body.get("inspection_request_id")
    if inspection_request_id is not None:
        inspection_request_id = records.to_int(inspection_request_id, "inspection_request_id")
    cylinder_test_id = body.get("cylinder_test_id")
    if cylinder_test_id is not None:
        cylinder_test_id = records.to_int(cylinder_test_id, "cylinder_test_id")
    prior_ref = body.get("prior_ncr_reference")
    if prior_ref is not None:
        prior_ref = require_text(prior_ref, "prior_ncr_reference")
    db = dbmod.ensure_initialized()
    with db.transaction() as t:
        pour = records.get_pour(t, ctx, pour_id)
        sc = records.team_scope(t, ctx)
        if inspection_request_id is not None:
            rows = sc.read("inspection_requests", {"id": inspection_request_id}, limit=1)
            if not rows:
                raise not_found("inspection request")
            if rows[0].get("pour_id") != pour_id:
                raise bad_value("inspection_request_id", "the inspection request does not belong to this pour")
        if cylinder_test_id is not None:
            rows = sc.read("cylinder_tests", {"id": cylinder_test_id}, limit=1)
            if not rows:
                raise not_found("cylinder test")
            if rows[0].get("pour_id") != pour_id:
                raise bad_value("cylinder_test_id", "the cylinder test does not belong to this pour")
        if prior_ref:
            earlier = sc.read("non_conformances", {"reference": prior_ref}, limit=1)
            if not earlier or earlier[0].get("state") not in ("closed", "accepted"):
                raise bad_value("prior_ncr_reference", "must name an earlier closed non-conformance of this site team")
        reference = records.next_ncr_reference(sc)
        now = clock.now_utc()
        ncr_id = sc.insert("non_conformances", {
            "pour_id": pour_id,
            "inspection_request_id": inspection_request_id,
            "cylinder_test_id": cylinder_test_id,
            "reference": reference,
            "description": description,
            "location": location,
            "found_at": found_at,
            "found_by": ctx.user_id,
            "state": "raised",
            "prior_ncr_reference": prior_ref,
            "created_at": now,
        })
    audit_service.log_state(db, ctx.site_team_id, "non_conformance", ncr_id, "non_conformance.raised", None, "raised",
                            ctx.user_id, {"pour_id": pour_id, "reference": reference, "description": description})
    audit_service.log_state(db, ctx.site_team_id, "pour", pour_id, "pour.non_conformance_raised", pour.get("state"),
                            pour.get("state"), ctx.user_id, {"ncr_id": ncr_id, "reference": reference})
    recipients = notification_service.recipients_quality(db, ctx.site_team_id, ctx.user_id)
    notification_service.alert(
        db, ctx.site_team_id, "non_conformance_raised",
        "Non-conformance raised",
        f"Non-conformance {reference} was raised against pour {pour.get('reference')} ({location}): {description}. "
        "Please agree a corrective action.",
        recipients, ctx.user_id, background_tasks,
    )
    return {"ncr_id": ncr_id, "reference": reference, "state": "raised"}


@router.post("/api/non-conformances/{ncr_id}/action")
def agree_action(ncr_id: int, background_tasks: BackgroundTasks, body: dict[str, Any] = Body(...),
                 ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_roles(ctx, "quality_engineer")
    require_fields(body, ("corrective_action", "assigned_to_id"))
    corrective_action = require_text(body.get("corrective_action"), "corrective_action")
    assigned_to_id = require_text(body.get("assigned_to_id"), "assigned_to_id")
    db = dbmod.ensure_initialized()
    with db.transaction() as t:
        ncr = records.get_ncr(t, ctx, ncr_id)
        if ncr.get("state") != "raised":
            raise conflict("only a raised non-conformance can have its corrective action agreed")
        people = {p["user_id"]: p for p in active_members(t, ctx.site_team_id)}
        if assigned_to_id not in people:
            raise bad_value("assigned_to_id", "must be an active member of this site team")
        now = clock.now_utc()
        sc = records.team_scope(t, ctx)
        sc.update("non_conformances", {
            "state": "action_agreed", "corrective_action": corrective_action,
            "assigned_to_id": assigned_to_id, "action_agreed_by": ctx.user_id, "action_agreed_at": now,
        }, {"id": ncr_id})
        pour = records.get_pour(t, ctx, ncr.get("pour_id"))
    audit_service.log_state(db, ctx.site_team_id, "non_conformance", ncr_id, "non_conformance.action_agreed",
                            "raised", "action_agreed", ctx.user_id,
                            {"assigned_to_id": assigned_to_id, "corrective_action": corrective_action})
    recipients = notification_service.recipients_quality_and_assigned(db, ctx.site_team_id, ctx.user_id, assigned_to_id)
    notification_service.alert(
        db, ctx.site_team_id, "non_conformance_waiting_closeout",
        "Non-conformance waiting for close-out",
        f"Non-conformance {ncr.get('reference')} on pour {pour.get('reference')} is waiting for close-out. "
        f"The agreed corrective action is: {corrective_action}.",
        recipients, ctx.user_id, background_tasks,
    )
    return {"ncr_id": ncr_id, "state": "action_agreed", "assigned_to_id": assigned_to_id}


@router.post("/api/non-conformances/{ncr_id}/close")
def close_ncr(ncr_id: int, body: dict[str, Any] = Body(...), ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_fields(body, ("action_taken", "photo_evidence_id", "close_note"))
    action_taken = require_text(body.get("action_taken"), "action_taken")
    photo_evidence_id = records.to_int(body.get("photo_evidence_id"), "photo_evidence_id")
    close_note = require_text(body.get("close_note"), "close_note")
    db = dbmod.ensure_initialized()
    solo_actor = False
    with db.transaction() as t:
        ncr = records.get_ncr(t, ctx, ncr_id)
        state = ncr.get("state")
        if state in ("closed", "accepted"):
            raise conflict("this non-conformance is closed and is never reopened")
        if state != "action_agreed":
            raise conflict("agree a corrective action before closing this non-conformance")
        photo = evidence_service.is_active_image(t, ctx, photo_evidence_id, record_type="non_conformance", record_id=ncr_id)
        if photo is None:
            raise bad_value("photo_evidence_id", "must be an active image attached to this non-conformance")
        other_quality = records.other_role_holders(t, ctx.site_team_id, "quality_engineer", ctx.user_id)
        if ctx.user_id == ncr.get("found_by"):
            if other_quality:
                raise conflict("another quality person must close a non-conformance they did not raise")
            solo_actor = True
        now = clock.now_utc()
        sc = records.team_scope(t, ctx)
        sc.update("non_conformances", {
            "state": "closed", "action_taken": action_taken, "photo_evidence_id": photo_evidence_id,
            "close_note": close_note, "closed_by": ctx.user_id, "closed_at": now, "solo_actor": solo_actor,
        }, {"id": ncr_id})
    audit_service.log_state(db, ctx.site_team_id, "non_conformance", ncr_id, "non_conformance.closed",
                            "action_agreed", "closed", ctx.user_id,
                            {"solo_actor": solo_actor, "photo_evidence_id": photo_evidence_id})
    return {"ncr_id": ncr_id, "state": "closed", "closed_by": ctx.user_id, "solo_actor": solo_actor}


@router.post("/api/non-conformances/{ncr_id}/accept")
def accept_ncr(ncr_id: int, body: dict[str, Any] = Body(...), ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_roles(ctx, "quality_engineer")
    require_fields(body, ("acceptance_reason",))
    acceptance_reason = require_text(body.get("acceptance_reason"), "acceptance_reason")
    db = dbmod.ensure_initialized()
    with db.transaction() as t:
        ncr = records.get_ncr(t, ctx, ncr_id)
        state = ncr.get("state")
        if state in ("closed", "accepted"):
            raise conflict("this non-conformance is closed and is never reopened")
        if state != "action_agreed":
            raise conflict("agree a corrective action before accepting this non-conformance")
        now = clock.now_utc()
        sc = records.team_scope(t, ctx)
        sc.update("non_conformances", {
            "state": "accepted", "acceptance_reason": acceptance_reason,
            "accepted_by": ctx.user_id, "accepted_at": now,
        }, {"id": ncr_id})
    audit_service.log_state(db, ctx.site_team_id, "non_conformance", ncr_id, "non_conformance.accepted",
                            "action_agreed", "accepted", ctx.user_id, {"acceptance_reason": acceptance_reason})
    return {"ncr_id": ncr_id, "state": "accepted", "accepted_by": ctx.user_id}


@router.get("/api/non-conformances")
def list_ncrs(
    pour_id: Optional[int] = Query(default=None),
    state: Optional[str] = Query(default=None),
    area: Optional[str] = Query(default=None),
    from_date: Optional[str] = Query(default=None),
    to_date: Optional[str] = Query(default=None),
    reference: Optional[str] = Query(default=None),
    ctx: Context = Depends(get_context),
) -> dict[str, Any]:
    if state is not None and state not in NCR_STATES:
        raise bad_value("state", f"must be one of {', '.join(NCR_STATES)}")
    start = clock.parse_date(from_date, "from_date") if from_date else None
    end = clock.parse_date(to_date, "to_date") if to_date else None
    if start and end and end < start:
        raise bad_value("to_date", "the end date cannot be before the start date")
    db = dbmod.ensure_initialized()
    sc = records.team_scope(db, ctx)
    pours = {p["id"]: p for p in sc.read("pours")}
    out = []
    for n in sc.read("non_conformances", order="-id"):
        pour = pours.get(n.get("pour_id"))
        if pour_id is not None and n.get("pour_id") != pour_id:
            continue
        if state and n.get("state") != state:
            continue
        if area and area.lower() not in ((pour or {}).get("area_element") or "").lower():
            continue
        if reference:
            needle = reference.lower()
            if needle not in ((pour or {}).get("reference") or "").lower() and needle not in (n.get("reference") or "").lower():
                continue
        day = clock.date_site(n.get("found_at"))
        if start and (day is None or day < start):
            continue
        if end and (day is None or day > end):
            continue
        out.append(records.ncr_summary(n, pour))
    return {"non_conformances": out, "count": len(out)}


@router.post("/api/non-conformances/{ncr_id}/corrections")
def correct_ncr(ncr_id: int, body: dict[str, Any] = Body(...), ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_fields(body, ("field", "new_value", "reason"))
    field = require_text(body.get("field"), "field")
    if field not in CORRECTABLE_FIELDS:
        raise bad_value("field", f"must be one of {', '.join(CORRECTABLE_FIELDS)}")
    reason = require_text(body.get("reason"), "reason")
    db = dbmod.ensure_initialized()
    with db.transaction() as t:
        ncr = records.get_ncr(t, ctx, ncr_id)
        if ncr.get("state") in ("closed", "accepted") and ctx.role not in ("quality_engineer", "administrator"):
            raise forbidden("a closed non-conformance may be corrected only by a quality engineer or administrator")
        if field == "found_at":
            new_val: Any = clock.parse_datetime(body.get("new_value"), "new_value")
            clock.refuse_future_datetime(new_val, "new_value")
        else:
            new_val = require_text(body.get("new_value"), "new_value")
        old_val = ncr.get(field)
        sc = records.team_scope(t, ctx)
        sc.update("non_conformances", {field: new_val}, {"id": ncr_id})
    corrections.record_correction(db, ctx.site_team_id, "non_conformance", ncr_id, field, old_val, new_val,
                                  reason, ctx.user_id)
    return {
        "ncr_id": ncr_id, "field": field,
        "old_value": corrections.text_value(old_val), "new_value": corrections.text_value(new_val),
    }
