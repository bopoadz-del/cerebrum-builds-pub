"""Inspection request and hold-release routes."""
from __future__ import annotations

import json
import uuid
from decimal import Decimal
from typing import Any, Optional

from fastapi import APIRouter, Request

from .. import audit, notifications, readiness, rbac
from ..auth import get_identity, read_json
from ..clock import now_utc, parse_iso, today_iso
from ..errors import conflict, not_found, require_fields, require_fixed, unprocessable
from ..files import evidence_list, mark_used
from ..state import run_write
from ..store import store

router = APIRouter()

IR_CORRECT_FIELDS = ["activity", "location", "drawing_ref", "spec_ref", "requested_at", "checks",
                     "signatory", "structural_hold_point", "points"]


def _tz(project_id: Optional[str], t: Any = None) -> str:
    reader = t if t is not None else store()
    p = reader.get("projects", project_id) if project_id else None
    return (p or {}).get("timezone") or ""


def _result_view(row: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
    if not row:
        return None
    return {
        "result_id": row["id"], "result": row.get("result"), "condition_note": row.get("condition_note"),
        "reason": row.get("reason"), "recorded_by": row.get("recorded_by"), "recorded_at": row.get("recorded_at"),
        "ncr_id": row.get("ncr_id"), "hold_released": bool(row.get("hold_released")),
        "previous_result_id": row.get("previous_result_id"), "corrects_result_id": row.get("corrects_result_id"),
    }


def _next_ir_number(t: Any, customer_id: str) -> str:
    rows = t.read("inspection_requests", {"customer_id": customer_id})
    highest = 0
    for r in rows:
        num = str(r.get("ir_number") or "")
        if num.startswith("IR-"):
            try:
                highest = max(highest, int(num[3:]))
            except ValueError:
                pass
    return f"IR-{highest + 1:04d}"


def _points_json(points: Any) -> tuple[list[dict[str, str]], str]:
    normalized = readiness.normalize_points(points)
    return normalized, json.dumps(normalized)


@router.post("/api/pours/{pour_id}/inspection-requests")
async def create_ir(pour_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    data = await read_json(request)
    require_fields(data, ["activity", "location", "drawing_ref", "spec_ref", "requested_at", "checks", "signatory", "points"])
    pour = store().require_one("pours", pour_id, identity.customer_id, "pour")
    rbac.require_project_role(identity, pour["project_id"], ["contractor"])
    tz = _tz(pour["project_id"])
    if pour.get("status") == "closed":
        raise conflict("a closed pour takes no new inspections")
    checks = data.get("checks")
    if not isinstance(checks, list) or not checks or any(not isinstance(c, str) or not c.strip() for c in checks):
        raise unprocessable("checks must be a non-empty list of checks", "checks")
    structural = data.get("structural_hold_point", False)
    if not isinstance(structural, bool):
        raise unprocessable("structural_hold_point must be true or false", "structural_hold_point")
    points, points_json = _points_json(data.get("points"))
    criteria_ready = readiness.criteria_ready(points)
    requested = parse_iso(data["requested_at"], "requested_at", default_tz=tz)
    now = now_utc()
    notice_hours = (requested - now).total_seconds() / 3600.0
    required_hours = 48 if structural else 24
    if notice_hours < required_hours:
        raise unprocessable(
            f"requested_at gives {notice_hours:.2f} hours notice; at least {required_hours} hours are required"
            + (" for a structural hold point" if structural else ""), "requested_at")
    customer_id = identity.customer_id

    def _do(t: Any) -> dict[str, Any]:
        current_pour = t.get("pours", pour_id)
        if current_pour.get("status") == "closed":
            raise conflict("a closed pour takes no new inspections")
        number = _next_ir_number(t, customer_id)
        ir_id = "ir_" + uuid.uuid4().hex
        ts = now_utc().isoformat()
        t.insert("inspection_requests", {
            "id": ir_id, "customer_id": customer_id, "project_id": current_pour["project_id"], "pour_id": pour_id,
            "ir_number": number, "activity": data["activity"].strip(), "location": data["location"].strip(),
            "drawing_ref": data["drawing_ref"].strip(), "spec_ref": data["spec_ref"].strip(),
            "requested_at": requested.isoformat(), "checks_json": json.dumps([c.strip() for c in checks]),
            "signatory": data["signatory"].strip(), "structural_hold_point": structural,
            "points_json": points_json, "status": "submitted", "notice_hours": str(round(notice_hours, 4)),
            "required_notice_hours": str(required_hours), "criteria_ready": bool(criteria_ready),
            "pour_held": True, "current_result_id": None, "hold_released": False,
            "created_by": identity.user_id, "created_at": ts, "updated_at": ts,
        })
        if current_pour.get("status") in ("planned", "held"):
            t.update("pours", {"status": "held", "hold_reason": f"inspection request {number} awaiting result",
                               "updated_at": ts}, {"id": pour_id})
        return {"ir_id": ir_id, "ir_number": number, "status": "submitted",
                "notice_hours": round(notice_hours, 3), "required_notice_hours": required_hours,
                "criteria_ready": bool(criteria_ready), "pour_held": True, "notices_raised": 0}
    result = run_write(customer_id, f"inspection.create:{pour_id}", data.get("idempotency_key"), _do)
    raised = notifications.role_holders_notice(
        customer_id, pour["project_id"], "supervising_engineer", "inspection_request",
        f"Inspection request {result['ir_number']}",
        f"Inspection request {result['ir_number']} for pour {pour.get('element_name')} was sent by the contractor.")
    result = {**result, "notices_raised": raised}
    audit.log(identity, "inspection.requested", resource_type="inspection_request", resource_id=result["ir_id"],
              project_id=pour["project_id"], category="inspection",
              details={"ir_number": result["ir_number"], "criteria_ready": result["criteria_ready"],
                       "notice_hours": result["notice_hours"]})
    return result


@router.get("/api/inspection-requests/{ir_id}")
async def read_ir(ir_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    ir = store().require_one("inspection_requests", ir_id, identity.customer_id, "inspection request")
    rbac.require_project_access(identity, ir["project_id"])
    results = store().read("inspection_results", {"customer_id": identity.customer_id, "ir_id": ir_id}, order="recorded_at")
    current = store().get("inspection_results", ir["current_result_id"]) if ir.get("current_result_id") else (results[-1] if results else None)
    corrs = store().read("inspection_corrections", {"customer_id": identity.customer_id, "ir_id": ir_id}, order="corrected_at")
    corrections = [{
        "correction_id": c["id"], "field_name": c.get("field_name"),
        "previous_value": json.loads(c.get("previous_value_json") or "null"),
        "new_value": json.loads(c.get("new_value_json") or "null"), "reason": c.get("reason"),
        "corrected_by": c.get("corrected_by"), "corrected_at": c.get("corrected_at"),
    } for c in corrs]
    return {
        "ir_id": ir["id"], "ir_number": ir.get("ir_number"), "activity": ir.get("activity"),
        "location": ir.get("location"), "drawing_ref": ir.get("drawing_ref"), "spec_ref": ir.get("spec_ref"),
        "requested_at": ir.get("requested_at"), "checks": json.loads(ir.get("checks_json") or "[]"),
        "signatory": ir.get("signatory"), "points": json.loads(ir.get("points_json") or "[]"),
        "status": ir.get("status"), "result": _result_view(current),
        "result_history": [_result_view(r) for r in results], "hold_released": bool(ir.get("hold_released")),
        "notice_hours": float(ir.get("notice_hours") or 0), "required_notice_hours": float(ir.get("required_notice_hours") or 24),
        "pour_blocked": not bool(ir.get("hold_released")),
        "evidence": evidence_list(identity.customer_id, "inspection_request", ir_id, _tz(ir.get("project_id"))),
        "corrections": corrections,
    }


def _ir_ncr(t: Any, identity: Any, ir: dict[str, Any], pour: dict[str, Any], result: str,
            condition_note: Optional[str], reason: Optional[str]) -> Optional[str]:
    from .nonconformances import create_ncr_record
    points = json.loads(ir.get("points_json") or "[]")
    quoted = "; ".join(f"{p.get('description')}: {p.get('criterion')}" for p in points) or ir.get("spec_ref") or "inspection requirement"
    text = f"Inspection result {result} on {ir.get('ir_number')}."
    if condition_note:
        text += f" Condition: {condition_note}"
    if reason:
        text += f" Reason: {reason}"
    ncr = create_ncr_record(
        t, customer_id=identity.customer_id, project_id=ir["project_id"], pour_id=ir["pour_id"],
        created_by=identity.user_id, location=ir.get("location") or "UNKNOWN", requirement_quoted=quoted,
        observation_date=today_iso(_tz(ir["project_id"], t)), observation_text=text,
        defect_type=f"Inspection result {result}", work_type="Inspection", supplier_name="UNKNOWN",
        inspection_request_id=ir["id"],
    )
    return ncr["id"]


@router.post("/api/inspection-requests/{ir_id}/result")
async def record_result(ir_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    data = await read_json(request)
    require_fields(data, ["result"])
    require_fixed(data, "result", ["ACCEPTED", "CONDITIONAL", "REJECTED"])
    result_name = data["result"]
    condition_note = data.get("condition_note") or ""
    reason = data.get("reason") or ""
    if result_name == "CONDITIONAL" and (not isinstance(condition_note, str) or not condition_note.strip()):
        raise unprocessable("condition_note is required for a CONDITIONAL result: write the condition into it", "condition_note")
    ir = store().require_one("inspection_requests", ir_id, identity.customer_id, "inspection request")
    rbac.require_project_role(identity, ir["project_id"], ["supervising_engineer"])
    customer_id = identity.customer_id

    def _do(t: Any) -> dict[str, Any]:
        current_ir = t.get("inspection_requests", ir_id)
        pour = t.get("pours", current_ir["pour_id"])
        if pour.get("status") == "closed":
            raise conflict("a closed pour takes no new work")
        if current_ir.get("current_result_id"):
            raise conflict("a result is already recorded for this request; use correct-result with a reason")
        if result_name == "ACCEPTED" and not current_ir.get("criteria_ready"):
            raise conflict("an ACCEPTED result cannot be recorded while a hold point's acceptance criterion is UNKNOWN")
        now = now_utc().isoformat()
        rid = "ires_" + uuid.uuid4().hex
        ncr_id = None
        if result_name in ("CONDITIONAL", "REJECTED"):
            ncr_id = _ir_ncr(t, identity, current_ir, pour, result_name, condition_note, reason)
        hold_released = result_name == "ACCEPTED"
        t.insert("inspection_results", {
            "id": rid, "customer_id": customer_id, "project_id": current_ir["project_id"], "ir_id": ir_id,
            "result": result_name, "condition_note": condition_note, "reason": reason,
            "recorded_by": identity.user_id, "recorded_at": now, "ncr_id": ncr_id,
            "hold_released": hold_released, "previous_result_id": None, "corrects_result_id": None,
        })
        t.update("inspection_requests", {"status": result_name, "current_result_id": rid,
                                         "hold_released": hold_released, "pour_held": not hold_released,
                                         "updated_at": now}, {"id": ir_id})
        if hold_released:
            if pour.get("status") in ("held", "planned"):
                t.update("pours", {"status": "planned", "hold_reason": None, "updated_at": now}, {"id": pour["id"]})
        else:
            patch = {"hold_reason": f"inspection {current_ir.get('ir_number')} result {result_name}", "updated_at": now}
            if pour.get("status") in ("planned", "held"):
                patch["status"] = "held"
            t.update("pours", patch, {"id": pour["id"]})
        return {"result_id": rid, "ir_id": ir_id, "result": result_name, "ir_status": result_name,
                "pour_status": t.get("pours", pour["id"])["status"], "hold_released": hold_released,
                "ncr_id": ncr_id, "notices_raised": 0}
    result = run_write(customer_id, f"inspection.result:{ir_id}", data.get("idempotency_key"), _do)
    raised = notifications.role_holders_notice(
        customer_id, ir["project_id"], "contractor", "inspection_result",
        f"Inspection result {result['result']} for {ir.get('ir_number')}",
        f"Inspection request {ir.get('ir_number')} was recorded as {result['result']}."
        + (f" NCR {result['ncr_id']} was raised." if result.get("ncr_id") else ""))
    result = {**result, "notices_raised": raised}
    audit.log(identity, "inspection.result_recorded", resource_type="inspection_request", resource_id=ir_id,
              project_id=ir["project_id"], category="inspection",
              details={"result": result["result"], "ncr_id": result.get("ncr_id"), "hold_released": result["hold_released"]})
    ev = [e["evidence_id"] for e in evidence_list(customer_id, "inspection_request", ir_id)]
    mark_used(customer_id, ev)
    return result


@router.post("/api/inspection-requests/{ir_id}/correct-result")
async def correct_result(ir_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    data = await read_json(request)
    require_fields(data, ["result", "reason"])
    require_fixed(data, "result", ["ACCEPTED", "CONDITIONAL", "REJECTED"])
    result_name = data["result"]
    condition_note = data.get("condition_note") or ""
    reason = str(data["reason"]).strip()
    if result_name == "CONDITIONAL" and not condition_note.strip():
        raise unprocessable("condition_note is required for a CONDITIONAL result", "condition_note")
    ir = store().require_one("inspection_requests", ir_id, identity.customer_id, "inspection request")
    rbac.require_project_role(identity, ir["project_id"], ["supervising_engineer"])
    customer_id = identity.customer_id

    def _do(t: Any) -> dict[str, Any]:
        current_ir = t.get("inspection_requests", ir_id)
        if not current_ir.get("current_result_id"):
            raise conflict("no result is recorded yet to correct")
        previous = t.get("inspection_results", current_ir["current_result_id"])
        pour = t.get("pours", current_ir["pour_id"])
        if result_name == "ACCEPTED" and not current_ir.get("criteria_ready"):
            raise conflict("an ACCEPTED result cannot be recorded while a hold point's acceptance criterion is UNKNOWN")
        now = now_utc().isoformat()
        rid = "ires_" + uuid.uuid4().hex
        ncr_id = None
        if result_name in ("CONDITIONAL", "REJECTED"):
            ncr_id = _ir_ncr(t, identity, current_ir, pour, result_name, condition_note, reason)
        elif result_name == "ACCEPTED":
            # The old non-accepted result's NCR is superseded by this correction; keep it visible and close it.
            old_ncr_id = previous.get("ncr_id")
            if old_ncr_id:
                old_ncr = t.get("nonconformances", old_ncr_id)
                if old_ncr and old_ncr.get("status") != "CLOSED":
                    t.update("nonconformances", {"status": "CLOSED", "closed_at": now,
                                                 "updated_at": now,
                                                 "verification_record": "Superseded by corrected inspection result"},
                             {"id": old_ncr_id})
                    t.insert("ncr_transitions", {
                        "id": "tr_" + uuid.uuid4().hex, "customer_id": customer_id, "ncr_id": old_ncr_id,
                        "from_status": old_ncr.get("status"), "to_status": "CLOSED",
                        "note": "Superseded by corrected inspection result", "disposition": old_ncr.get("disposition"),
                        "client_waiver_reference": old_ncr.get("client_waiver_reference"),
                        "verification_record": "Superseded by corrected inspection result", "possible_cause": None,
                        "actor_id": identity.user_id, "actor_role": "supervising_engineer", "same_person": False,
                        "created_at": now,
                    })
        hold_released = result_name == "ACCEPTED"
        t.insert("inspection_results", {
            "id": rid, "customer_id": customer_id, "project_id": current_ir["project_id"], "ir_id": ir_id,
            "result": result_name, "condition_note": condition_note, "reason": reason,
            "recorded_by": identity.user_id, "recorded_at": now, "ncr_id": ncr_id,
            "hold_released": hold_released, "previous_result_id": previous["id"], "corrects_result_id": previous["id"],
        })
        t.update("inspection_requests", {"status": result_name, "current_result_id": rid,
                                         "hold_released": hold_released, "pour_held": not hold_released,
                                         "updated_at": now}, {"id": ir_id})
        if hold_released:
            if pour.get("status") in ("held", "planned"):
                t.update("pours", {"status": "planned", "hold_reason": None, "updated_at": now}, {"id": pour["id"]})
        else:
            patch = {"hold_reason": f"inspection {current_ir.get('ir_number')} corrected to {result_name}", "updated_at": now}
            if pour.get("status") in ("planned", "held"):
                patch["status"] = "held"
            t.update("pours", patch, {"id": pour["id"]})
        history_count = len(t.read("inspection_results", {"customer_id": customer_id, "ir_id": ir_id}))
        return {"new_result_id": rid, "previous_result_id": previous["id"], "result": result_name,
                "ir_status": result_name, "ncr_id": ncr_id, "history_count": history_count, "notices_raised": 0}
    result = run_write(customer_id, f"inspection.correct_result:{ir_id}", data.get("idempotency_key"), _do)
    raised = notifications.role_holders_notice(
        customer_id, ir["project_id"], "contractor", "inspection_result",
        f"Inspection result corrected for {ir.get('ir_number')}",
        f"Inspection result for {ir.get('ir_number')} was corrected to {result['result']}: {reason}")
    result = {**result, "notices_raised": raised}
    audit.log(identity, "inspection.result_corrected", resource_type="inspection_request", resource_id=ir_id,
              project_id=ir["project_id"], category="inspection",
              details={"result": result["result"], "reason": reason, "previous_result_id": result["previous_result_id"]})
    return result


@router.post("/api/inspection-requests/{ir_id}/corrections")
async def correct_ir(ir_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    data = await read_json(request)
    require_fields(data, ["field_name", "corrected_value", "reason"])
    field = data["field_name"]
    if field not in IR_CORRECT_FIELDS:
        raise unprocessable(f"field_name must be one of: {', '.join(IR_CORRECT_FIELDS)}", "field_name")
    ir = store().require_one("inspection_requests", ir_id, identity.customer_id, "inspection request")
    rbac.require_project_role(identity, ir["project_id"], ["contractor", "supervising_engineer"])
    tz = _tz(ir["project_id"])
    reason = str(data["reason"]).strip()
    new_value = data["corrected_value"]
    new_requested = None
    new_points = None
    new_checks = None
    new_structural = None
    if field == "requested_at":
        new_requested = parse_iso(new_value, "corrected_value", default_tz=tz)
        new_value = new_requested.isoformat()
    elif field == "checks":
        if not isinstance(new_value, list) or not new_value or any(not isinstance(c, str) or not c.strip() for c in new_value):
            raise unprocessable("corrected_value for checks must be a non-empty list of checks", "corrected_value")
        new_checks = [c.strip() for c in new_value]
    elif field == "points":
        new_points, _ = _points_json(new_value)
        new_value = new_points
    elif field == "structural_hold_point":
        if not isinstance(new_value, bool):
            raise unprocessable("corrected_value for structural_hold_point must be true or false", "corrected_value")
        new_structural = new_value
    elif field in ("activity", "location", "drawing_ref", "spec_ref", "signatory"):
        if not isinstance(new_value, str) or not new_value.strip():
            raise unprocessable("corrected_value must not be blank", "corrected_value")
        new_value = new_value.strip()
    customer_id = identity.customer_id

    def _do(t: Any) -> dict[str, Any]:
        current = t.get("inspection_requests", ir_id)
        pour = t.get("pours", current["pour_id"])
        old_notice = float(current.get("notice_hours") or 0)
        required = float(current.get("required_notice_hours") or 24)
        points = json.loads(current.get("points_json") or "[]")
        requested_text = current.get("requested_at")
        checks = json.loads(current.get("checks_json") or "[]")
        structural = bool(current.get("structural_hold_point"))
        if field == "requested_at":
            requested_text = new_requested.isoformat()
        if field == "points":
            points = new_points
        if field == "checks":
            checks = new_checks
        if field == "structural_hold_point":
            structural = new_structural
            required = 48.0 if structural else 24.0
        requested_dt = parse_iso(requested_text, "requested_at", default_tz=tz)
        new_notice = (requested_dt - now_utc()).total_seconds() / 3600.0
        if field == "requested_at" and new_notice + 1e-9 < old_notice:
            raise unprocessable("requested_at may only lengthen the notice already given or keep it", "corrected_value")
        if new_notice < required:
            raise unprocessable(f"requested_at gives {new_notice:.2f} hours notice; at least {required:.0f} hours are required", "corrected_value")
        ready = readiness.criteria_ready(points)
        previous_value = {
            "activity": current.get("activity"), "location": current.get("location"),
            "drawing_ref": current.get("drawing_ref"), "spec_ref": current.get("spec_ref"),
            "requested_at": current.get("requested_at"), "checks": checks if field != "checks" else json.loads(current.get("checks_json") or "[]"),
            "signatory": current.get("signatory"), "structural_hold_point": structural if field != "structural_hold_point" else not structural,
            "points": points if field != "points" else json.loads(current.get("points_json") or "[]"),
        }.get(field)
        if field == "structural_hold_point":
            previous_value = not structural
        new_stored = {"activity": new_value, "location": new_value, "drawing_ref": new_value, "spec_ref": new_value,
                      "requested_at": requested_text, "checks": checks, "signatory": new_value,
                      "structural_hold_point": structural, "points": points}.get(field)
        patch: dict[str, Any] = {"updated_at": now_utc().isoformat(), "notice_hours": str(round(new_notice, 4)),
                                 "required_notice_hours": str(required), "criteria_ready": bool(ready)}
        if field == "checks":
            patch["checks_json"] = json.dumps(checks)
        elif field == "points":
            patch["points_json"] = json.dumps(points)
        elif field == "requested_at":
            patch["requested_at"] = requested_text
        elif field == "structural_hold_point":
            patch["structural_hold_point"] = structural
        else:
            patch[field] = new_value
        status = current.get("status")
        if not ready and current.get("hold_released"):
            patch["hold_released"] = False
            patch["pour_held"] = True
            status = "submitted"
            patch["status"] = status
            if pour.get("status") in ("planned", "held"):
                t.update("pours", {"status": "held", "hold_reason": f"inspection {current.get('ir_number')} criteria not ready"}, {"id": pour["id"]})
        t.update("inspection_requests", patch, {"id": ir_id})
        cid = "ircorr_" + uuid.uuid4().hex
        t.insert("inspection_corrections", {
            "id": cid, "customer_id": customer_id, "ir_id": ir_id, "field_name": field,
            "previous_value_json": json.dumps(previous_value), "new_value_json": json.dumps(new_stored),
            "reason": reason, "corrected_by": identity.user_id, "corrected_at": now_utc().isoformat(),
        })
        return {"correction_id": cid, "ir_id": ir_id, "field_name": field, "previous_value": previous_value,
                "new_value": new_stored, "notice_hours": round(new_notice, 3), "required_notice_hours": required,
                "criteria_ready": bool(ready), "status": status,
                "recalculated": {"notice_hours": round(new_notice, 3), "required_notice_hours": required,
                                 "criteria_ready": bool(ready), "status": status}}
    result = run_write(customer_id, f"inspection.correction:{ir_id}", data.get("idempotency_key"), _do)
    audit.log(identity, "inspection.corrected", resource_type="inspection_request", resource_id=ir_id,
              project_id=ir["project_id"], category="inspection",
              details={"field_name": field, "reason": reason, "criteria_ready": result.get("criteria_ready")})
    return result
