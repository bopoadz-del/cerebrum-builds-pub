"""Non-conformance lifecycle routes: raise, read, transition one fixed status at a time, correct."""
from __future__ import annotations

import json
import uuid
from datetime import date
from typing import Any, Optional

from fastapi import APIRouter, Request

from .. import audit, notifications, rbac
from ..auth import get_identity, read_json, person_name
from ..calculations import limits
from ..clock import now_iso, now_utc, parse_iso, today_iso
from ..errors import AppError, conflict, forbidden, not_found, require_fields, require_fixed, unprocessable
from ..files import evidence_list, evidence_view, mark_used
from ..recurrence import risk_for_ncr, risk_view, update_recurrence
from ..state import NCR_STATUSES, NCR_TRANSITIONS, run_write
from ..store import store

router = APIRouter()

DISPOSITIONS = ["USE_AS_IS", "REPAIR", "REJECT", "CONCESSION"]
NCR_FIELDS = ["location", "requirement_quoted", "observation_date", "observation_text", "defect_type",
              "work_type", "supplier_name", "disposition", "client_waiver_reference", "verification_record",
              "possible_cause"]


def _project_tz(project_id: Optional[str], t: Any = None) -> str:
    if not project_id:
        return ""
    reader = t if t is not None else store()
    p = reader.get("projects", project_id)
    return (p or {}).get("timezone") or ""


def _next_ncr_number(t: Any, customer_id: str, tz: Optional[str]) -> str:
    year = date.fromisoformat(today_iso(tz)).year
    prefix = f"NCR-{year}-"
    rows = t.read("nonconformances", {"customer_id": customer_id})
    highest = 0
    for r in rows:
        num = str(r.get("ncr_number") or "")
        if num.startswith(prefix):
            try:
                highest = max(highest, int(num[len(prefix):]))
            except ValueError:
                pass
    return f"{prefix}{highest + 1:03d}"


def create_ncr_record(t: Any, *, customer_id: str, project_id: str, pour_id: Optional[str], created_by: str,
                      location: str, requirement_quoted: str, observation_date: str, observation_text: str,
                      defect_type: str, work_type: str, supplier_name: str,
                      inspection_request_id: Optional[str] = None, cylinder_test_id: Optional[str] = None,
                      evidence_file_ids: Optional[list[str]] = None) -> dict[str, Any]:
    """Internal helper: insert the NCR, its opening trail row and recurrence risk inside the caller's transaction."""
    tz = _project_tz(project_id, t)
    now = now_utc().isoformat()
    ncr_id = "ncr_" + uuid.uuid4().hex
    number = _next_ncr_number(t, customer_id, tz)
    entry = limits.defect_entry(customer_id, defect_type, t)
    row = {
        "id": ncr_id, "customer_id": customer_id, "project_id": project_id, "pour_id": pour_id,
        "inspection_request_id": inspection_request_id, "cylinder_test_id": cylinder_test_id,
        "ncr_number": number, "location": location.strip(), "requirement_quoted": requirement_quoted.strip(),
        "observation_date": observation_date, "observation_text": observation_text.strip(),
        "defect_type": defect_type.strip(), "work_type": work_type.strip(), "supplier_name": supplier_name.strip(),
        "evidence_file_ids_json": json.dumps(evidence_file_ids or []), "severity": entry["severity"],
        "required_action": entry["action"], "disposition": None, "client_waiver_required": False,
        "client_waiver_reference": None, "possible_cause": None, "possible_cause_is_hypothesis": True,
        "status": "RAISED", "verification_record": None, "closed_at": None, "recurrence_risk_id": None,
        "created_by": created_by, "created_at": now, "updated_at": now,
    }
    t.insert("nonconformances", row)
    risk_id = update_recurrence(t, customer_id, row)
    if risk_id:
        row["recurrence_risk_id"] = risk_id
        t.update("nonconformances", {"recurrence_risk_id": risk_id}, {"id": ncr_id})
    t.insert("ncr_transitions", {
        "id": "tr_" + uuid.uuid4().hex, "customer_id": customer_id, "ncr_id": ncr_id, "from_status": "",
        "to_status": "RAISED", "note": "Non-conformance raised", "disposition": None,
        "client_waiver_reference": None, "verification_record": None, "possible_cause": None,
        "actor_id": created_by, "actor_role": None, "same_person": False, "created_at": now,
    })
    return row


def _transition_list(customer_id: str, ncr_id: str, t: Any = None) -> list[dict[str, Any]]:
    reader = t if t is not None else store()
    rows = reader.read("ncr_transitions", {"customer_id": customer_id, "ncr_id": ncr_id}, order="created_at")
    out = []
    for r in rows:
        out.append({
            "transition_id": r["id"], "from_status": r.get("from_status"), "to_status": r.get("to_status"),
            "status": r.get("to_status"), "note": r.get("note"), "disposition": r.get("disposition"),
            "client_waiver_reference": r.get("client_waiver_reference"),
            "verification_record": r.get("verification_record"), "possible_cause": r.get("possible_cause"),
            "actor_id": r.get("actor_id"), "actor_role": r.get("actor_role"),
            "same_person": bool(r.get("same_person")), "created_at": r.get("created_at"),
        })
    return out


@router.post("/api/nonconformances")
async def create_ncr(request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    data = await read_json(request)
    require_fields(data, ["pour_id", "location", "requirement_quoted", "observation_date", "observation_text",
                          "defect_type", "work_type", "supplier_name"])
    pour = store().require_one("pours", data["pour_id"], identity.customer_id, "pour")
    project_id = pour["project_id"]
    rbac.require_project_role(identity, project_id, ["supervising_engineer"])
    tz = _project_tz(project_id)
    try:
        obs_day = date.fromisoformat(str(data["observation_date"])[:10])
    except Exception:
        raise unprocessable("observation_date must be an ISO date", "observation_date")
    if obs_day > date.fromisoformat(today_iso(tz)):
        raise unprocessable("observation_date must not be in the future", "observation_date")
    insp_id = data.get("inspection_request_id")
    if insp_id:
        ir = store().get("inspection_requests", insp_id)
        if not ir or ir.get("customer_id") != identity.customer_id:
            raise not_found("inspection request")
    test_id = data.get("cylinder_test_id")
    if test_id:
        tst = store().get("cylinder_tests", test_id)
        if not tst or tst.get("customer_id") != identity.customer_id:
            raise not_found("cylinder test")
    ev_ids = data.get("evidence_file_ids") or []
    if not isinstance(ev_ids, list):
        raise unprocessable("evidence_file_ids must be a list", "evidence_file_ids")
    for eid in ev_ids:
        e = store().get("evidence_files", str(eid))
        if not e or e.get("customer_id") != identity.customer_id:
            raise not_found("evidence")

    def _do(t: Any) -> dict[str, Any]:
        row = create_ncr_record(
            t, customer_id=identity.customer_id, project_id=project_id, pour_id=pour["id"],
            created_by=identity.user_id, location=data["location"], requirement_quoted=data["requirement_quoted"],
            observation_date=obs_day.isoformat(), observation_text=data["observation_text"],
            defect_type=data["defect_type"], work_type=data["work_type"], supplier_name=data["supplier_name"],
            inspection_request_id=insp_id, cylinder_test_id=test_id, evidence_file_ids=ev_ids,
        )
        return {"ncr_id": row["id"], "ncr_number": row["ncr_number"], "status": row["status"],
                "severity": row["severity"], "required_action": row["required_action"],
                "disposition": row["disposition"], "client_waiver_required": row["client_waiver_required"],
                "created_at": row["created_at"], "recurrence_risk_id": row["recurrence_risk_id"]}
    result = run_write(identity.customer_id, "nonconformances.create", data.get("idempotency_key"), _do)
    audit.log(identity, "ncr.raised", resource_type="nonconformance", resource_id=result["ncr_id"],
              project_id=project_id, category="ncr", details={"ncr_number": result["ncr_number"], "severity": result["severity"]})
    return result


@router.get("/api/nonconformances")
async def list_ncrs(request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    if not identity.customer_id:
        return {"records": [], "count": 0}
    rows = store().read("nonconformances", {"customer_id": identity.customer_id}, order="created_at")
    records = [{
        "ncr_id": r["id"], "ncr_number": r.get("ncr_number"), "pour_id": r.get("pour_id"),
        "project_id": r.get("project_id"), "status": r.get("status"), "severity": r.get("severity"),
        "disposition": r.get("disposition"), "defect_type": r.get("defect_type"), "location": r.get("location"),
        "created_at": r.get("created_at"), "recurrence_risk_id": r.get("recurrence_risk_id"),
    } for r in rows]
    return {"records": records, "count": len(records)}


def _ncr_evidence(customer_id: str, ncr: dict[str, Any]) -> list[dict[str, Any]]:
    tz = _project_tz(ncr.get("project_id"))
    rows = evidence_list(customer_id, "nonconformance", ncr["id"], tz)
    seen = {r["evidence_id"] for r in rows}
    try:
        linked_ids = json.loads(ncr.get("evidence_file_ids_json") or "[]")
    except Exception:
        linked_ids = []
    for eid in linked_ids:
        if eid in seen:
            continue
        row = store().get("evidence_files", str(eid))
        if row and row.get("customer_id") == customer_id:
            rows.append(evidence_view(row, tz))
            seen.add(eid)
    return rows


@router.get("/api/nonconformances/{ncr_id}")
async def read_ncr(ncr_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    ncr = store().require_one("nonconformances", ncr_id, identity.customer_id, "non-conformance")
    rbac.require_project_access(identity, ncr["project_id"])
    history = _transition_list(identity.customer_id, ncr_id)
    approvals = [h for h in history if h.get("to_status") in ("DISPOSITION REVIEWED", "APPROVED", "CLOSED")]
    risk = risk_for_ncr(ncr)
    corrs = store().read("ncr_corrections", {"customer_id": identity.customer_id, "ncr_id": ncr_id}, order="created_at")
    corrections = [{
        "correction_id": c["id"], "field_name": c.get("field_name"), "previous_value": c.get("previous_value"),
        "new_value": c.get("new_value"), "reason": c.get("reason"), "corrected_by": c.get("corrected_by"),
        "created_at": c.get("created_at"),
        "disposition_reapproval_required": bool(c.get("disposition_reapproval_required")),
    } for c in corrs]
    flags = [{"step": h.get("to_status"), "actor_id": h.get("actor_id"), "actor_role": h.get("actor_role"),
              "same_person": True} for h in history if h.get("same_person")]
    return {
        "ncr_id": ncr["id"], "ncr_number": ncr.get("ncr_number"), "pour_id": ncr.get("pour_id"),
        "location": ncr.get("location"), "requirement_quoted": ncr.get("requirement_quoted"),
        "observation_date": ncr.get("observation_date"), "observation_text": ncr.get("observation_text"),
        "defect_type": ncr.get("defect_type"), "work_type": ncr.get("work_type"),
        "supplier_name": ncr.get("supplier_name"), "severity": ncr.get("severity"),
        "required_action": ncr.get("required_action"), "status": ncr.get("status"),
        "disposition": ncr.get("disposition"), "approval_history": approvals, "status_history": history,
        "evidence": _ncr_evidence(identity.customer_id, ncr),
        "corrections": corrections, "verification_record": ncr.get("verification_record"),
        "client_waiver_reference": ncr.get("client_waiver_reference"), "same_person_flags": flags,
        "recurrence_count": int((risk or {}).get("occurrence_count") or 0), "recurrence_risk": risk,
        "recurrence_risk_id": (risk or {}).get("recurrence_risk_id") or ncr.get("recurrence_risk_id"),
    }


def _check_waiver_reference(t: Any, customer_id: str, ncr_id: Optional[str], reference: Optional[str]) -> None:
    """A waiver reference belongs to one non-conformance of one customer; another customer may use the same."""
    ref = (reference or "").strip()
    if not ref:
        return
    for row in t.read("nonconformances", {"customer_id": customer_id}):
        if row.get("id") == ncr_id:
            continue
        if str(row.get("client_waiver_reference") or "").strip() == ref:
            raise AppError(409, f"client_waiver_reference {ref!r} already belongs to non-conformance {row.get('ncr_number')}",
                           field="client_waiver_reference")


@router.post("/api/nonconformances/{ncr_id}/transition")
async def transition_ncr(ncr_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    data = await read_json(request)
    require_fields(data, ["target_status", "note"])
    require_fixed(data, "target_status", NCR_STATUSES)
    if data.get("disposition") not in (None, ""):
        require_fixed(data, "disposition", DISPOSITIONS)
    ncr = store().require_one("nonconformances", ncr_id, identity.customer_id, "non-conformance")
    project_id = ncr["project_id"]
    rbac.require_project(identity, project_id)
    roles = set(rbac.roles_on_project(identity, project_id))
    if rbac.is_admin(identity):
        roles |= set(rbac.PROJECT_ROLES)
    target = data["target_status"]
    allowed = NCR_TRANSITIONS.allowed_actors.get(target, set())
    matched = [r for r in ("contractor", "supervising_engineer", "quality_manager", "client_representative", "admin") if r in roles and r in allowed]
    if matched:
        actor_role = matched[0]
    elif rbac.is_admin(identity):
        actor_role = "admin"
    else:
        if not roles:
            raise forbidden("no role on this project")
        raise forbidden(f"role {sorted(roles)[0]!r} may not move a non-conformance to {target}; allowed: {', '.join(sorted(allowed))}")
    if actor_role not in allowed and not rbac.is_admin(identity):
        raise forbidden(f"role {actor_role!r} may not move a non-conformance to {target}")

    notices_raised = 0
    notices_to_send: list[tuple[str, str, str]] = []
    # Replay-safe transition and all checks inside one transaction.
    def _do(t: Any) -> dict[str, Any]:
        current = t.get("nonconformances", ncr_id)
        current_status = current["status"]
        if current_status == target:
            prior = [h for h in _transition_list(identity.customer_id, ncr_id, t) if h.get("to_status") == target]
            tr = prior[-1] if prior else {}
            return {"transition_id": tr.get("transition_id") or ("tr_" + uuid.uuid4().hex), "ncr_id": ncr_id,
                    "from_status": tr.get("from_status") or current_status, "status": target,
                    "disposition": current.get("disposition"),
                    "approval_required": False, "same_person": bool(tr.get("same_person")),
                    "closed_at": current.get("closed_at"), "notices_raised": 0}
        NCR_TRANSITIONS.check(current_status, target, actor_role)
        now = now_utc().isoformat()
        patch: dict[str, Any] = {"status": target, "updated_at": now}
        disposition = data.get("disposition") or current.get("disposition")
        waiver = data.get("client_waiver_reference") or current.get("client_waiver_reference")
        verification = data.get("verification_record") or current.get("verification_record")
        possible_cause = data.get("possible_cause") or current.get("possible_cause")
        same_person = False
        if target == "DISPOSITION PROPOSED":
            if not data.get("disposition"):
                raise unprocessable("disposition is required when proposing a disposition", "disposition")
            disposition = data["disposition"]
            patch["disposition"] = disposition
            patch["client_waiver_required"] = disposition == "CONCESSION"
        if target == "APPROVED":
            if not disposition:
                raise unprocessable("no disposition has been proposed to approve", "disposition")
            if disposition == "CONCESSION" and not (data.get("client_waiver_reference") or current.get("client_waiver_reference")):
                raise unprocessable("client_waiver_reference is required for a CONCESSION", "client_waiver_reference")
            if data.get("client_waiver_reference"):
                waiver = data["client_waiver_reference"]
                patch["client_waiver_reference"] = waiver
            patch["client_waiver_required"] = disposition == "CONCESSION"
        if data.get("client_waiver_reference") or waiver:
            _check_waiver_reference(t, identity.customer_id, ncr_id, waiver)
        if target == "CLOSED":
            if not isinstance(data.get("verification_record"), str) or not data["verification_record"].strip():
                raise unprocessable("verification_record is required to close a non-conformance", "verification_record")
            verification = data["verification_record"].strip()
            patch["verification_record"] = verification
            patch["closed_at"] = now
        if data.get("possible_cause"):
            patch["possible_cause"] = data["possible_cause"]
            patch["possible_cause_is_hypothesis"] = True
        # Same-person checks for review, approval and closure.
        history = _transition_list(identity.customer_id, ncr_id, t)
        proposer = next((h["actor_id"] for h in history if h.get("to_status") == "DISPOSITION PROPOSED"), None)
        owner_for = {"DISPOSITION REVIEWED": proposer, "APPROVED": proposer, "CLOSED": current.get("created_by")}
        if target in owner_for:
            owner = owner_for[target]
            same_person = rbac.same_person_decision(identity.customer_id, project_id, actor_role, identity.user_id, owner, t)
        t.update("nonconformances", patch, {"id": ncr_id})
        tr_id = "tr_" + uuid.uuid4().hex
        t.insert("ncr_transitions", {
            "id": tr_id, "customer_id": identity.customer_id, "ncr_id": ncr_id, "from_status": current_status,
            "to_status": target, "note": data["note"].strip(), "disposition": disposition if target in ("DISPOSITION PROPOSED", "APPROVED") else data.get("disposition"),
            "client_waiver_reference": waiver if target == "APPROVED" else data.get("client_waiver_reference"),
            "verification_record": verification if target == "CLOSED" else data.get("verification_record"),
            "possible_cause": data.get("possible_cause"), "actor_id": identity.user_id, "actor_role": actor_role,
            "same_person": bool(same_person), "created_at": now,
        })
        return {"transition_id": tr_id, "ncr_id": ncr_id, "from_status": current_status, "status": target,
                "disposition": disposition, "approval_required": target == "APPROVED",
                "same_person": bool(same_person), "closed_at": patch.get("closed_at") if target == "CLOSED" else current.get("closed_at"),
                "notices_raised": 0}
    result = run_write(identity.customer_id, f"ncr.transition:{ncr_id}", data.get("idempotency_key"), _do)
    # Notices outside the transaction, only for a new transition.
    if result.get("from_status") != result.get("status"):
        if result["status"] == "DISPOSITION PROPOSED":
            notices_raised = notifications.role_holders_notice(
                identity.customer_id, project_id, "quality_manager", "ncr_action",
                f"NCR {ncr.get('ncr_number')} review due",
                f"Disposition {result.get('disposition')} proposed on {ncr.get('ncr_number')}: review is due.")
        elif result["status"] == "DISPOSITION REVIEWED":
            notices_raised = notifications.role_holders_notice(
                identity.customer_id, project_id, "client_representative", "ncr_action",
                f"NCR {ncr.get('ncr_number')} disposition awaiting approval",
                f"Disposition {result.get('disposition')} on {ncr.get('ncr_number')} awaits the client's representative approval.")
        elif result["status"] == "VERIFYING":
            notices_raised = notifications.role_holders_notice(
                identity.customer_id, project_id, "supervising_engineer", "ncr_action",
                f"NCR {ncr.get('ncr_number')} repair ready to verify",
                f"The repair for {ncr.get('ncr_number')} is ready for verification.")
    if result.get("from_status") != result.get("status"):
        audit.log(identity, "ncr.transition", resource_type="nonconformance", resource_id=ncr_id, project_id=project_id,
                  category="ncr", details={"from": result.get("from_status"), "to": result.get("status"),
                                           "actor_role": actor_role, "same_person": result.get("same_person")})
        if result.get("status") == "APPROVED":
            ev = {e["evidence_id"] for e in evidence_list(identity.customer_id, "nonconformance", ncr_id)}
            try:
                ev.update(str(x) for x in json.loads(ncr.get("evidence_file_ids_json") or "[]"))
            except Exception:
                pass
            mark_used(identity.customer_id, sorted(ev))
    result = {**result, "notices_raised": notices_raised}
    return result


@router.post("/api/nonconformances/{ncr_id}/corrections")
async def correct_ncr(ncr_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    data = await read_json(request)
    require_fields(data, ["field_name", "corrected_value", "reason"])
    field = data["field_name"]
    if field not in NCR_FIELDS:
        raise unprocessable(f"field_name must be one of: {', '.join(NCR_FIELDS)}", "field_name")
    ncr = store().require_one("nonconformances", ncr_id, identity.customer_id, "non-conformance")
    rbac.require_project_access(identity, ncr["project_id"])
    new_value = data["corrected_value"]
    reason = str(data["reason"]).strip()
    if not reason:
        raise unprocessable("reason is required", "reason")
    tz = _project_tz(ncr.get("project_id"))
    if field == "observation_date":
        try:
            d = date.fromisoformat(str(new_value)[:10])
        except Exception:
            raise unprocessable("corrected_value must be an ISO date", "corrected_value")
        if d > date.fromisoformat(today_iso(tz)):
            raise unprocessable("observation_date must not be in the future", "corrected_value")
        new_value = d.isoformat()
    if field == "disposition":
        if new_value not in DISPOSITIONS:
            raise unprocessable(f"disposition must be one of: {', '.join(DISPOSITIONS)}", "corrected_value")
    if field in ("location", "requirement_quoted", "observation_text", "defect_type", "work_type", "supplier_name"):
        if not isinstance(new_value, str) or not new_value.strip():
            raise unprocessable("corrected_value must not be blank", "corrected_value")

    def _do(t: Any) -> dict[str, Any]:
        current = t.get("nonconformances", ncr_id)
        previous = current.get(field)
        patch: dict[str, Any] = {field: new_value, "updated_at": now_utc().isoformat()}
        reapproval = False
        if field == "defect_type":
            entry = limits.defect_entry(identity.customer_id, str(new_value), t)
            patch["severity"] = entry["severity"]
            patch["required_action"] = entry["action"]
        if field == "disposition":
            reapproval = str(previous) != str(new_value)
            patch["client_waiver_required"] = new_value == "CONCESSION"
            if reapproval and current.get("status") in ("APPROVED", "IMPLEMENTING", "VERIFYING", "CLOSED"):
                patch["status"] = "DISPOSITION REVIEWED"
                patch["closed_at"] = None
        if field == "client_waiver_reference":
            _check_waiver_reference(t, identity.customer_id, ncr_id, str(new_value) if new_value is not None else None)
            patch["client_waiver_required"] = bool(new_value)
        cid = "ncorr_" + uuid.uuid4().hex
        t.update("nonconformances", patch, {"id": ncr_id})
        t.insert("ncr_corrections", {
            "id": cid, "customer_id": identity.customer_id, "ncr_id": ncr_id, "field_name": field,
            "previous_value": None if previous is None else str(previous), "new_value": str(new_value),
            "reason": reason, "corrected_by": identity.user_id, "created_at": now_utc().isoformat(),
            "disposition_reapproval_required": bool(reapproval),
        })
        updated = t.get("nonconformances", ncr_id)
        return {"correction_id": cid, "ncr_id": ncr_id, "status": updated["status"],
                "disposition_reapproval_required": bool(reapproval),
                "recalculated": {"status": updated["status"], "severity": updated.get("severity"),
                                 "required_action": updated.get("required_action"),
                                 "disposition": updated.get("disposition")}}
    result = run_write(identity.customer_id, f"ncr.correction:{ncr_id}", data.get("idempotency_key"), _do)
    audit.log(identity, "ncr.corrected", resource_type="nonconformance", resource_id=ncr_id,
              project_id=ncr.get("project_id"), category="ncr",
              details={"field_name": field, "reason": reason, "disposition_reapproval_required": result.get("disposition_reapproval_required")})
    return result
