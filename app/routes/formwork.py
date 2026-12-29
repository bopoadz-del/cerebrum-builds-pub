"""Formwork parts: waiting for clearance, one active clearance per part, removal only from it, sign-off and corrections."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, BackgroundTasks, Body, Depends

from .. import clock
from .. import db as dbmod
from ..errors import bad_value, conflict, forbidden, not_found, require_fields, require_text
from ..security import Context, get_context, require_roles
from ..services import audit_service, corrections, notification_service, records

router = APIRouter()

EVIDENCE_TYPES = ("cylinder_result", "curing_period")
CORRECTABLE_FIELDS = ("part_name", "removed_at")


@router.post("/api/pours/{pour_id}/formwork-parts")
def register_part(pour_id: int, body: dict[str, Any] = Body(...), ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_roles(ctx, "site_engineer", "site_supervisor")
    require_fields(body, ("part_name",))
    part_name = require_text(body.get("part_name"), "part_name")
    db = dbmod.ensure_initialized()
    with db.transaction() as t:
        pour = records.get_pour(t, ctx, pour_id)
        if pour.get("state") in ("signed_off", "called_off"):
            raise conflict("this pour is closed and takes no new formwork parts")
        sc = records.team_scope(t, ctx)
        existing = sc.read("formwork_parts", {"pour_id": pour_id})
        if any((p.get("part_name") or "").lower() == part_name.lower() for p in existing):
            raise bad_value("part_name", "this pour already has a formwork part with that name")
        part_id = sc.insert("formwork_parts", {
            "pour_id": pour_id, "part_name": part_name, "state": "waiting_for_clearance",
            "created_by": ctx.user_id, "created_at": clock.now_utc(),
        })
    audit_service.log_state(db, ctx.site_team_id, "formwork_part", part_id, "formwork_part.registered", None,
                            "waiting_for_clearance", ctx.user_id, {"pour_id": pour_id, "part_name": part_name})
    return {"part_id": part_id, "part_name": part_name, "state": "waiting_for_clearance"}


@router.post("/api/formwork-parts/{part_id}/clearances")
def give_clearance(part_id: int, background_tasks: BackgroundTasks, body: dict[str, Any] = Body(...),
                   ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_roles(ctx, "site_engineer", "quality_engineer")
    require_fields(body, ("evidence_type",))
    evidence_type = require_text(body.get("evidence_type"), "evidence_type")
    if evidence_type not in EVIDENCE_TYPES:
        raise bad_value("evidence_type", f"must be one of {', '.join(EVIDENCE_TYPES)}")
    cylinder_test_id = None
    if evidence_type == "cylinder_result":
        if body.get("cylinder_test_id") is None:
            raise bad_value("cylinder_test_id", "a cylinder test is required for cylinder_result evidence")
        cylinder_test_id = records.to_int(body.get("cylinder_test_id"), "cylinder_test_id")
    db = dbmod.ensure_initialized()
    with db.transaction() as t:
        part = records.get_part(t, ctx, part_id)
        pour = records.get_pour(t, ctx, part.get("pour_id"))
        state = pour.get("state")
        if state in ("signed_off", "called_off"):
            raise conflict("this pour is closed and takes no new formwork clearance")
        if state != "placed":
            raise conflict("a formwork clearance is given only after placement has been recorded")
        if part.get("state") == "cleared":
            raise conflict("this part already has an active clearance")
        if part.get("state") in ("removed", "signed_off"):
            raise conflict("this part was already removed")
        if part.get("state") != "waiting_for_clearance":
            raise conflict("this part is not waiting for a clearance")
        sc = records.team_scope(t, ctx)
        rested_strength = None
        curing_days = None
        if evidence_type == "cylinder_result":
            tests = sc.read("cylinder_tests", {"id": cylinder_test_id}, limit=1)
            if not tests:
                raise not_found("cylinder test")
            test = tests[0]
            if test.get("pour_id") != part.get("pour_id"):
                raise bad_value("cylinder_test_id", "the cylinder test does not belong to this pour")
            derived = records.derived_test_state(test)
            if derived in ("cast", "awaited"):
                raise conflict("the cylinder result is still awaited and cannot support a clearance")
            if derived == "written_off":
                raise conflict("the cylinder test was written off and cannot support a clearance")
            result = records.get_result(t, ctx, test.get("result_id"))
            if result is None:
                raise conflict("the cylinder result is not entered yet")
            if result.get("passed") is False:
                raise bad_value("cylinder_test_id", "the cylinder result failed and cannot support a clearance")
            rested_strength = result.get("strength_mpa")
        else:
            curing_days = pour.get("curing_period_days")
            cylinder_test_id = None  # ignored for curing_period evidence
        now = clock.now_utc()
        clearance_id = sc.insert("formwork_clearances", {
            "part_id": part_id, "pour_id": part.get("pour_id"), "evidence_type": evidence_type,
            "cylinder_test_id": cylinder_test_id, "curing_period_days": curing_days,
            "rested_strength_mpa": rested_strength, "state": "active",
            "given_by": ctx.user_id, "given_at": now,
        })
        removals = sc.read("formwork_removals", {"part_id": part_id})
        new_part_state = "removed" if removals else "cleared"
        sc.update("formwork_parts", {"state": new_part_state, "active_clearance_id": int(clearance_id)}, {"id": part_id})
        for removal in removals:
            sc.update("formwork_removals", {"lapsed": False}, {"id": removal["id"]})
    audit_service.log_state(db, ctx.site_team_id, "formwork_part", part_id, "formwork_part.cleared",
                            "waiting_for_clearance", new_part_state, ctx.user_id,
                            {"clearance_id": clearance_id, "evidence_type": evidence_type,
                             "cylinder_test_id": cylinder_test_id})
    recipients = notification_service.recipients_supervisors(db, ctx.site_team_id, ctx.user_id)
    notification_service.alert(
        db, ctx.site_team_id, "formwork_clearance_waiting",
        "Formwork clearance waiting for removal",
        f"Formwork part {part.get('part_name')} on pour {pour.get('reference')} is cleared and waiting for removal.",
        recipients, ctx.user_id, background_tasks,
    )
    return {"clearance_id": int(clearance_id), "part_id": part_id, "state": "active", "evidence_type": evidence_type}


@router.post("/api/formwork-parts/{part_id}/removals")
def record_removal(part_id: int, body: dict[str, Any] = Body(...), ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_roles(ctx, "site_supervisor")
    require_fields(body, ("clearance_id", "removed_at"))
    clearance_id = records.to_int(body.get("clearance_id"), "clearance_id")
    removed_at = clock.parse_datetime(body.get("removed_at"), "removed_at")
    clock.refuse_future_datetime(removed_at, "removed_at")
    db = dbmod.ensure_initialized()
    with db.transaction() as t:
        part = records.get_part(t, ctx, part_id)
        pour = records.get_pour(t, ctx, part.get("pour_id"))
        if pour.get("state") != "placed":
            raise conflict("a removal is recorded only for a pour whose placement is recorded and not closed")
        if part.get("state") in ("removed", "signed_off"):
            raise conflict("a removal is recorded once per part")
        if part.get("state") != "cleared":
            raise conflict("a part is recorded as removed only after an active clearance")
        sc = records.team_scope(t, ctx)
        clearances = sc.read("formwork_clearances", {"id": clearance_id}, limit=1)
        if not clearances:
            raise not_found("formwork clearance")
        clearance = clearances[0]
        if clearance.get("part_id") != part_id:
            raise bad_value("clearance_id", "the clearance is not for this part")
        if clearance.get("state") != "active":
            raise conflict("the clearance has lapsed and a new clearance is needed")
        if sc.read("formwork_removals", {"part_id": part_id}, limit=1):
            raise conflict("a removal was already recorded once for this part")
        now = clock.now_utc()
        removal_id = sc.insert("formwork_removals", {
            "part_id": part_id, "pour_id": part.get("pour_id"), "clearance_id": clearance_id,
            "removed_at": removed_at, "removed_by": ctx.user_id, "state": "removed",
            "lapsed": False, "created_at": now,
        })
        sc.update("formwork_parts", {"state": "removed", "removal_id": int(removal_id)}, {"id": part_id})
    audit_service.log_state(db, ctx.site_team_id, "formwork_part", part_id, "formwork_part.removed", "cleared", "removed",
                            ctx.user_id, {"removal_id": removal_id, "clearance_id": clearance_id,
                                          "removed_at": clock.iso_site(removed_at)})
    return {"removal_id": int(removal_id), "part_id": part_id, "state": "removed",
            "removed_at": clock.iso_site(removed_at)}


@router.post("/api/formwork-removals/{removal_id}/signoff")
def sign_off_removal(removal_id: int, ctx: Context = Depends(get_context)) -> dict[str, Any]:
    db = dbmod.ensure_initialized()
    with db.transaction() as t:
        removal = records.get_removal(t, ctx, removal_id)
        if removal.get("state") == "signed_off":
            raise conflict("this removal is already signed off")
        clearance = records.get_clearance(t, ctx, removal.get("clearance_id"))
        part = records.get_part(t, ctx, removal.get("part_id"))
        if removal.get("lapsed"):
            raise conflict("the clearance lapsed; wait for the engineer to give a new clearance")
        if clearance.get("state") != "active":
            active_id = part.get("active_clearance_id")
            if not active_id:
                raise conflict("the clearance lapsed; wait for the engineer to give a new clearance")
            clearance = records.get_clearance(t, ctx, active_id)
            if clearance.get("state") != "active" or clearance.get("part_id") != part["id"]:
                raise conflict("the clearance lapsed; wait for the engineer to give a new clearance")
        if ctx.user_id != clearance.get("given_by") and not ctx.is_administrator:
            raise forbidden("only the engineer who gave the clearance may sign off this removal")
        giver_memberships = records.team_scope(t, ctx).read("memberships", {"user_id": clearance.get("given_by"), "active": True}, limit=1)
        giver_role = (giver_memberships[0].get("role") if giver_memberships else ctx.role)
        if giver_role in ("site_engineer", "quality_engineer"):
            other_engineers = records.other_role_holders(t, ctx.site_team_id, giver_role, ctx.user_id)
        else:
            other_engineers = [
                p for p in records.active_members(t, ctx.site_team_id)
                if p["role"] in ("site_engineer", "quality_engineer") and p["user_id"] != ctx.user_id
            ]
        solo_actor = len(other_engineers) == 0
        now = clock.now_utc()
        sc = records.team_scope(t, ctx)
        sc.update("formwork_removals", {
            "state": "signed_off", "signed_off_by": ctx.user_id, "signed_off_at": now,
        }, {"id": removal_id})
        sc.update("formwork_parts", {"state": "signed_off"}, {"id": part["id"]})
    audit_service.log_state(db, ctx.site_team_id, "formwork_part", part["id"], "formwork_part.signed_off",
                            removal.get("state"), "signed_off", ctx.user_id,
                            {"removal_id": removal_id, "clearance_id": clearance["id"]})
    return {"removal_id": removal_id, "state": "signed_off", "signed_off_by": ctx.user_id, "solo_actor": solo_actor}


@router.post("/api/formwork-removals/{removal_id}/corrections")
def correct_removal(removal_id: int, body: dict[str, Any] = Body(...), ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_fields(body, ("field", "new_value", "reason"))
    field = require_text(body.get("field"), "field")
    if field not in CORRECTABLE_FIELDS:
        raise bad_value("field", f"must be one of {', '.join(CORRECTABLE_FIELDS)}")
    reason = require_text(body.get("reason"), "reason")
    db = dbmod.ensure_initialized()
    with db.transaction() as t:
        removal = records.get_removal(t, ctx, removal_id)
        part = records.get_part(t, ctx, removal.get("part_id"))
        signed = removal.get("state") == "signed_off" or part.get("state") == "signed_off"
        if signed and ctx.role not in ("quality_engineer", "administrator"):
            raise forbidden("a signed-off removal may be corrected only by a quality engineer or administrator")
        if field == "part_name":
            new_val: Any = require_text(body.get("new_value"), "new_value")
            old_val = part.get("part_name")
            records.team_scope(t, ctx).update("formwork_parts", {"part_name": new_val}, {"id": part["id"]})
        else:
            new_val = clock.parse_datetime(body.get("new_value"), "new_value")
            clock.refuse_future_datetime(new_val, "new_value")
            old_val = removal.get("removed_at")
            records.team_scope(t, ctx).update("formwork_removals", {"removed_at": new_val}, {"id": removal_id})
        state = removal.get("state")
    corrections.record_correction(db, ctx.site_team_id, "formwork_removal", removal_id, field, old_val, new_val,
                                  reason, ctx.user_id)
    return {
        "removal_id": removal_id, "field": field,
        "old_value": corrections.text_value(old_val), "new_value": corrections.text_value(new_val),
        "state": state,
    }
