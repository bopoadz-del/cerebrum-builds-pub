"""Pour routes: planning (formula 1), start, finish/reconciliation (formula 2), corrections, closeout and reopen."""
from __future__ import annotations

import json
import uuid
from decimal import Decimal
from typing import Any, Optional

from fastapi import APIRouter, Request

from .. import audit, rbac
from ..auth import get_identity, read_json, person_name
from ..calculations import formulas, limits
from ..calculations.exact import decimal, num, shown
from ..clock import now_iso, now_utc, parse_iso, today_iso
from ..errors import conflict, forbidden, not_found, require_fields, require_fixed, unprocessable
from ..files import evidence_list
from ..state import run_write
from ..store import store

router = APIRouter()

POUR_CORRECTABLE = [
    "element_name", "location", "drawing_ref", "spec_ref", "concrete_grade", "shape", "length_m", "width_m",
    "thickness_m", "diameter_m", "height_m", "element_count", "waste_percent", "mass_concrete", "started_at",
    "finished_at", "volume_poured_m3", "strength_at_striking_nmm2", "recorded_strength_at_striking_nmm2",
]


def _tz(project_id: Optional[str], t: Any = None) -> str:
    reader = t if t is not None else store()
    p = reader.get("projects", project_id) if project_id else None
    return (p or {}).get("timezone") or ""


def _num_from_str(value: Any, places: Optional[int] = None) -> Any:
    if value in (None, ""):
        return None
    try:
        return num(decimal(value), places)
    except Exception:
        return value


def _formula_view(row: dict[str, Any]) -> dict[str, Any]:
    def load(name: str, default: Any) -> Any:
        try:
            return json.loads(row.get(name) or "") if row.get(name) else default
        except Exception:
            return default
    return {
        "result_id": row["id"], "formula_key": row.get("formula_key"), "formula": row.get("formula_text"),
        "inputs": load("inputs_json", {}), "result": load("result_json", {}), "unit": row.get("unit"),
        "display": load("display", {}), "defaults_used": load("defaults_used_json", []),
        "overrides_used": load("overrides_used_json", []), "sources": load("sources_json", []),
        "compared": load("compared_json", {}), "is_acceptance_result": bool(row.get("is_acceptance_result")),
        "label": row.get("label"), "supersedes_result_id": row.get("supersedes_result_id"),
        "record_type": row.get("record_type"), "record_id": row.get("record_id"), "created_at": row.get("created_at"),
    }


def _formula_results_for_pour(customer_id: str, pour: dict[str, Any]) -> list[dict[str, Any]]:
    st = store()
    rows = [r for r in st.read("formula_results", {"customer_id": customer_id}, order="created_at")
            if r.get("record_id") == pour["id"] or (r.get("record_type") == "pour" and r.get("record_id") == pour["id"])]
    test_ids = {t["id"] for t in st.read("cylinder_tests", {"customer_id": customer_id, "pour_id": pour["id"]})}
    for r in st.read("formula_results", {"customer_id": customer_id}, order="created_at"):
        if r.get("record_type") == "cylinder_test" and r.get("record_id") in test_ids and r not in rows:
            rows.append(r)
    return [_formula_view(r) for r in rows]


def _current_readings(customer_id: str, pour_id: str) -> list[dict[str, Any]]:
    rows = store().read("temperature_readings", {"customer_id": customer_id, "pour_id": pour_id}, order="reading_order")
    return [r for r in rows if not r.get("superseded_by")]


def _temperature_monitoring(customer_id: str, pour: dict[str, Any]) -> dict[str, Any]:
    readings = _current_readings(customer_id, pour["id"])
    resolved = limits.resolve_settings(customer_id, pour.get("project_id")) if customer_id else {}
    missing: list[str] = []
    total_hours = Decimal(0)
    diffs: list[Decimal] = []
    any_risk = False
    for i, r in enumerate(readings):
        total_hours += decimal(r.get("duration_hours") or 0)
        if r.get("risk"):
            any_risk = True
        if pour.get("mass_concrete"):
            if r.get("core_temperature_c") in (None, ""):
                missing.append(f"core_temperatures_c[{i}]")
            if r.get("surface_temperature_c") in (None, ""):
                missing.append(f"surface_temperatures_c[{i}]")
        if r.get("difference_c") not in (None, ""):
            try:
                diffs.append(decimal(r["difference_c"]))
            except Exception:
                pass
    complete = bool(readings and total_hours >= Decimal(168) and not missing)
    if complete and len(diffs) >= 2:
        complete = diffs[-1] <= diffs[-2]
    reading_views = [{
        "reading_id": r["id"], "reading_order": r.get("reading_order"),
        "temperature_c": _num_from_str(r.get("temperature_c")),
        "duration_hours": _num_from_str(r.get("duration_hours")),
        "core_temperature_c": _num_from_str(r.get("core_temperature_c")),
        "surface_temperature_c": _num_from_str(r.get("surface_temperature_c")),
        "difference_c": _num_from_str(r.get("difference_c")),
        "recorded_at": r.get("recorded_at"), "risk": bool(r.get("risk")),
        "risk_reason": r.get("risk_reason"), "label": (
            f"Reading {int(r.get('reading_order') or 0) + 1} — {r.get('temperature_c')} degC for {r.get('duration_hours')} h"
            + (f" — core {r.get('core_temperature_c')} / surface {r.get('surface_temperature_c')}" if r.get("core_temperature_c") is not None else "")
        ),
    } for r in readings]
    return {
        "readings_count": len(readings), "total_hours": num(total_hours, 3),
        "max_difference_c": num(max(diffs), 3) if diffs else None,
        "any_risk": any_risk, "monitoring_complete": complete, "missing_values": missing,
        "red_hours": 168, "readings": reading_views,
    }


def _exceedance_view(row: dict[str, Any]) -> dict[str, Any]:
    decisions = store().read("exceedance_decisions", {"customer_id": row["customer_id"], "exceedance_id": row["id"]}, order="created_at")
    d = decisions[-1] if decisions else {}
    return {
        "exceedance_id": row["id"], "hold_id": row.get("hold_id"), "pour_id": row.get("pour_id"),
        "arrival_temperature_c": _num_from_str(row.get("arrival_temperature_c")),
        "limit_temperature_c": _num_from_str(row.get("limit_temperature_c")), "limit_source": row.get("limit_source"),
        "status": row.get("status"), "authorised_role": row.get("authorised_role"),
        "authority_source": row.get("authority_source"), "requires_decision": bool(row.get("requires_decision")),
        "concrete_discharged_as_accepted": bool(row.get("concrete_discharged_as_accepted")),
        "reported_by": row.get("reported_by"), "created_at": row.get("created_at"),
        "decision_id": d.get("id"), "decision": d.get("decision"), "decider_name": d.get("decider_name"),
        "decider_role": d.get("decider_role"), "reason": d.get("reason"), "reference": d.get("reference"),
        "same_person": bool(d.get("same_person")), "authority_recorded_by_person": bool(d.get("authority_recorded_by_person")),
        "decided_at": d.get("created_at"),
    }


def _closing_conditions(customer_id: str, pour: dict[str, Any], t: Any = None) -> dict[str, bool]:
    st = t if t is not None else store()
    irs = st.read("inspection_requests", {"customer_id": customer_id, "pour_id": pour["id"]})
    inspection_accepted = False
    for ir in irs:
        if ir.get("current_result_id"):
            res = st.get("inspection_results", ir["current_result_id"])
            if res and res.get("result") == "ACCEPTED":
                inspection_accepted = True
    accs = st.read("strength_acceptances", {"customer_id": customer_id, "pour_id": pour["id"]}, order="created_at")
    strength_accepted = bool(accs and accs[-1].get("status") == "accepted")
    ncrs = st.read("nonconformances", {"customer_id": customer_id, "pour_id": pour["id"]})
    all_closed = all(n.get("status") == "CLOSED" for n in ncrs)
    return {"inspection_accepted": inspection_accepted, "strength_accepted": strength_accepted, "all_ncrs_closed": all_closed}


def _accepted_inspection(customer_id: str, pour_id: str, t: Any = None) -> bool:
    st = t if t is not None else store()
    for ir in st.read("inspection_requests", {"customer_id": customer_id, "pour_id": pour_id}):
        if ir.get("current_result_id") and ir.get("hold_released"):
            res = st.get("inspection_results", ir["current_result_id"])
            if res and res.get("result") == "ACCEPTED":
                return True
    return False


def _latest_reconciliation(customer_id: str, pour_id: str) -> Optional[dict[str, Any]]:
    rows = store().read("reconciliations", {"customer_id": customer_id, "pour_id": pour_id}, order="created_at")
    return rows[-1] if rows else None


@router.post("/api/pours")
async def plan_pour(request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    data = await read_json(request)
    require_fields(data, ["project_id", "element_name", "location", "drawing_ref", "spec_ref", "concrete_grade", "shape"])
    require_fixed(data, "concrete_grade", formulas.GRADE_LIST)
    require_fixed(data, "shape", ["rectangular", "cylindrical"])
    rbac.require_project_access(identity, data["project_id"])
    if "mass_concrete" in data and not isinstance(data.get("mass_concrete"), bool):
        raise unprocessable("mass_concrete must be true or false", "mass_concrete")
    calc = formulas.formula_1(data)
    net = calc["net_volume"]
    order = calc["order_volume"]
    net_display = shown(net, 3)
    order_display = shown(order, 3) if order is not None else None
    count = int(decimal(calc["inputs"]["element_count"]))
    mass = bool(data.get("mass_concrete", False))
    customer_id = identity.customer_id

    def _do(t: Any) -> dict[str, Any]:
        pour_id = "pour_" + uuid.uuid4().hex
        now = now_utc().isoformat()
        dims = calc["inputs"]
        row = {
            "id": pour_id, "customer_id": customer_id, "project_id": data["project_id"],
            "element_name": data["element_name"].strip(), "location": data["location"].strip(),
            "drawing_ref": data["drawing_ref"].strip(), "spec_ref": data["spec_ref"].strip(),
            "concrete_grade": data["concrete_grade"], "shape": data["shape"],
            "length_m": dims.get("length_m"), "width_m": dims.get("width_m"), "thickness_m": dims.get("thickness_m"),
            "diameter_m": dims.get("diameter_m"), "height_m": dims.get("height_m"), "element_count": count,
            "waste_percent": dims.get("waste_percent"), "mass_concrete": mass,
            "net_planned_volume_m3": net_display, "net_planned_volume_exact": str(net),
            "order_volume_m3": order_display, "status": "planned",
            "hold_reason": "awaiting accepted inspection", "started_at": None, "finished_at": None,
            "volume_poured_m3": None, "difference_m3": None, "difference_percent": None, "deviation_grade": None,
            "ncr_id": None, "closure_id": None, "reopened_count": 0, "over_temperature_hold": False,
            "created_by": identity.user_id, "created_at": now, "updated_at": now,
        }
        t.insert("pours", row)
        fr_id = formulas.record_formula_result(
            t, customer_id=customer_id, project_id=data["project_id"], record_type="pour", record_id=pour_id,
            formula_key="formula_1", formula_text=calc["formula_text"], inputs=calc["inputs"], result=calc["result"],
            unit="m3", display={"net_volume_display": net_display, "order_volume_display": order_display},
            defaults_used=calc["defaults_used"], overrides_used=calc["overrides_used"], sources=calc["sources"],
            compared={}, is_acceptance_result=False, label="Planned volume before the pour", created_by=identity.user_id,
        )
        return {"pour_id": pour_id, "status": "planned", "net_planned_volume_m3": num(net, 3),
                "order_volume_m3": num(order, 3) if order is not None else None,
                "net_volume_display": net_display, "waste_note": calc["waste_note"],
                "formula_result_id": fr_id, "missing_fields": []}
    result = run_write(customer_id, "pours.create", data.get("idempotency_key"), _do)
    audit.log(identity, "pour.planned", resource_type="pour", resource_id=result["pour_id"],
              project_id=data["project_id"], category="pour",
              details={"element_name": data["element_name"], "net_volume_m3": result["net_volume_display"],
                       "waste_note": result["waste_note"]})
    return result


@router.get("/api/pours")
async def list_pours(request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    if not identity.customer_id:
        return {"pours": [], "count": 0}
    rows = store().read("pours", {"customer_id": identity.customer_id}, order="created_at")
    pours = [{
        "pour_id": r["id"], "project_id": r.get("project_id"), "element_name": r.get("element_name"),
        "location": r.get("location"), "concrete_grade": r.get("concrete_grade"), "shape": r.get("shape"),
        "mass_concrete": bool(r.get("mass_concrete")), "status": r.get("status"),
        "hold_reason": r.get("hold_reason"),
        "net_planned_volume_m3": _num_from_str(r.get("net_planned_volume_m3")),
        "order_volume_m3": _num_from_str(r.get("order_volume_m3")),
        "started_at": r.get("started_at"), "finished_at": r.get("finished_at"), "created_at": r.get("created_at"),
    } for r in rows]
    return {"pours": pours, "count": len(pours)}


@router.get("/api/pours/{pour_id}")
async def read_pour(pour_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    pour = store().require_one("pours", pour_id, identity.customer_id, "pour")
    rbac.require_project_access(identity, pour["project_id"])
    tz = _tz(pour["project_id"])
    rec = _latest_reconciliation(identity.customer_id, pour_id)
    cond = _closing_conditions(identity.customer_id, pour)
    excs = store().read("temperature_exceedances", {"customer_id": identity.customer_id, "pour_id": pour_id}, order="created_at")
    approval_requests = store().read("approval_requests", {"customer_id": identity.customer_id, "pour_id": pour_id}, order="created_at")
    approvals = store().read("approvals", {"customer_id": identity.customer_id, "pour_id": pour_id}, order="created_at")
    from ..auth import person_name
    return {
        "pour_id": pour["id"], "project_id": pour["project_id"], "element_name": pour.get("element_name"),
        "location": pour.get("location"), "drawing_ref": pour.get("drawing_ref"), "spec_ref": pour.get("spec_ref"),
        "concrete_grade": pour.get("concrete_grade"), "mass_concrete": bool(pour.get("mass_concrete")),
        "status": pour.get("status"), "hold_reason": pour.get("hold_reason"),
        "net_planned_volume_m3": _num_from_str(pour.get("net_planned_volume_m3")),
        "order_volume_m3": _num_from_str(pour.get("order_volume_m3")),
        "started_at": pour.get("started_at"), "finished_at": pour.get("finished_at"),
        "volume_poured_m3": _num_from_str(pour.get("volume_poured_m3")),
        "difference_m3": _num_from_str((rec or {}).get("difference_m3") if rec else pour.get("difference_m3")),
        "difference_percent": _num_from_str((rec or {}).get("difference_percent") if rec else pour.get("difference_percent")),
        "deviation_grade": (rec or {}).get("deviation_grade") if rec else pour.get("deviation_grade"),
        "ncr_id": (rec or {}).get("ncr_id") if rec else pour.get("ncr_id"),
        "closure_id": pour.get("closure_id"), "reopened_count": int(pour.get("reopened_count") or 0),
        "formula_results": _formula_results_for_pour(identity.customer_id, pour),
        "temperature_monitoring": _temperature_monitoring(identity.customer_id, pour),
        "closing_conditions": cond,
        "evidence": evidence_list(identity.customer_id, "pour", pour_id, tz),
        "temperature_holds": [_exceedance_view(e) for e in excs],
        "approval_requests": [{
            "approval_request_id": r["id"], "status": r.get("status"), "reason": r.get("reason"),
            "requester_name": person_name(r.get("requester_id") or ""), "requester_id": r.get("requester_id"),
            "expires_at": r.get("expires_at"), "reference": r.get("reference"), "note": r.get("note"),
            "decided_by_name": person_name(r.get("decided_by")) if r.get("decided_by") else None,
            "same_person": bool(r.get("same_person")), "created_at": r.get("created_at"),
            "label": f"Pour {pour.get('element_name')} — approval request ({r.get('status')}) — {r.get('reason') or ''}",
        } for r in approval_requests],
        "approvals": [{
            "approval_id": r["id"], "status": r.get("status"), "reference": r.get("reference"),
            "approved_by_name": person_name(r.get("approved_by") or ""), "approved_by": r.get("approved_by"),
            "same_person": bool(r.get("same_person")), "withdrawn_by_name": person_name(r.get("withdrawn_by")) if r.get("withdrawn_by") else None,
            "withdraw_reason": r.get("withdraw_reason"), "expires_at": r.get("expires_at"),
            "created_at": r.get("created_at"),
            "label": f"Pour {pour.get('element_name')} — approval {r.get('reference') or r['id']} ({r.get('status')})",
        } for r in approvals],
    }


@router.post("/api/pours/{pour_id}/start")
async def start_pour(pour_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    data = await read_json(request)
    require_fields(data, ["started_at"])
    pour = store().require_one("pours", pour_id, identity.customer_id, "pour")
    rbac.require_project_access(identity, pour["project_id"])
    started_at = parse_iso(data["started_at"], "started_at", default_tz=_tz(pour["project_id"])).isoformat()

    def _do(t: Any) -> dict[str, Any]:
        current = t.get("pours", pour_id)
        if current["status"] == "closed":
            raise conflict("a closed pour takes no new work")
        if current["status"] in ("in_progress", "finished"):
            return {"pour_id": pour_id, "status": current["status"], "started_at": current.get("started_at")}
        if current["status"] == "held" or not _accepted_inspection(identity.customer_id, pour_id, t):
            if not _accepted_inspection(identity.customer_id, pour_id, t):
                raise conflict("the pour is held: no ACCEPTED inspection result exists")
        if current["status"] == "planned" and not _accepted_inspection(identity.customer_id, pour_id, t):
            raise conflict("the pour is held: no ACCEPTED inspection result exists")
        t.update("pours", {"status": "in_progress", "hold_reason": None, "started_at": started_at,
                           "updated_at": now_utc().isoformat()}, {"id": pour_id})
        return {"pour_id": pour_id, "status": "in_progress", "started_at": started_at}
    result = run_write(identity.customer_id, f"pour.start:{pour_id}", data.get("idempotency_key"), _do)
    audit.log(identity, "pour.started", resource_type="pour", resource_id=pour_id, project_id=pour["project_id"],
              category="pour", details={"started_at": result.get("started_at")})
    return result


def _ncr_for_major_volume(t: Any, identity: Any, pour: dict[str, Any], calc: dict[str, Any], poured: Decimal) -> Optional[str]:
    from .nonconformances import create_ncr_record
    planned = decimal(pour.get("net_planned_volume_exact") or pour.get("net_planned_volume_m3"), "net_planned_volume_m3")
    tz = _tz(pour["project_id"], t)
    cutoff = calc["thresholds"]["cutoff_percent"]
    ncr = create_ncr_record(
        t, customer_id=identity.customer_id, project_id=pour["project_id"], pour_id=pour["id"],
        created_by=identity.user_id, location=pour.get("location") or "UNKNOWN",
        requirement_quoted=f"Volume poured within {cutoff}% of the planned {num(planned, 3)} m3",
        observation_date=today_iso(tz),
        observation_text=(f"Volume poured {num(poured, 3)} m3 differs from planned {num(planned, 3)} m3 by "
                          f"{num(calc['percent'], 3)}% ({calc['deviation_grade']})"),
        defect_type="Volume deviation", work_type="Concrete pour", supplier_name="UNKNOWN",
    )
    return ncr["id"]


@router.post("/api/pours/{pour_id}/finish")
async def finish_pour(pour_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    data = await read_json(request)
    require_fields(data, ["finished_at", "volume_poured_m3"])
    pour = store().require_one("pours", pour_id, identity.customer_id, "pour")
    rbac.require_project_access(identity, pour["project_id"])
    tz = _tz(pour["project_id"])
    finished_at = parse_iso(data["finished_at"], "finished_at", default_tz=tz).isoformat()
    poured = decimal(data["volume_poured_m3"], "volume_poured_m3")
    if poured < 0:
        raise unprocessable("volume_poured_m3 must not be negative", "volume_poured_m3")
    resolved = limits.resolve_settings(identity.customer_id, pour["project_id"])
    planned = decimal(pour.get("net_planned_volume_exact") or pour.get("net_planned_volume_m3"), "net_planned_volume_m3")
    calc = formulas.formula_2(planned, poured, resolved=resolved)

    def _do(t: Any) -> dict[str, Any]:
        current = t.get("pours", pour_id)
        if current["status"] == "closed":
            raise conflict("a closed pour takes no new work")
        if current["status"] in ("planned", "held"):
            raise conflict("the pour has not started; finish is refused while the pour is not finished")
        if current["status"] == "finished":
            raise conflict("the pour is already finished; correct volume_poured_m3 with a reason if it was entered wrong")
        if current["status"] != "in_progress":
            raise conflict(f"the pour is {current['status']} and cannot be finished")
        now = now_utc().isoformat()
        rec_id = "rec_" + uuid.uuid4().hex
        ncr_id = None
        if calc["requires_inspection"]:
            ncr_id = _ncr_for_major_volume(t, identity, current, calc, poured)
        t.insert("reconciliations", {
            "id": rec_id, "customer_id": identity.customer_id, "pour_id": pour_id,
            "project_id": current["project_id"], "planned_volume_m3": str(planned),
            "volume_poured_m3": str(poured), "difference_m3": str(calc["difference"]),
            "difference_percent": str(calc["percent"]), "deviation_grade": calc["deviation_grade"],
            "ncr_id": ncr_id, "requires_inspection": calc["requires_inspection"],
            "requires_reason": calc["requires_reason"], "deviation_reason": data.get("deviation_reason"),
            "created_by": identity.user_id, "created_at": now,
        })
        formulas.record_formula_result(
            t, customer_id=identity.customer_id, project_id=current["project_id"], record_type="pour",
            record_id=pour_id, formula_key="formula_2", formula_text=calc["formula_text"], inputs=calc["inputs"],
            result=calc["result"], unit="%", display={"difference_m3": shown(calc["difference"], 3),
            "difference_percent": shown(calc["percent"], 1), "deviation_grade": calc["deviation_grade"]},
            defaults_used=calc["defaults_used"], overrides_used=calc["overrides_used"], sources=calc["sources"],
            compared=calc["compared"], is_acceptance_result=False, label="Volume poured against planned",
            created_by=identity.user_id,
        )
        t.update("pours", {
            "status": "finished", "finished_at": finished_at, "volume_poured_m3": str(poured),
            "difference_m3": str(calc["difference"]), "difference_percent": str(calc["percent"]),
            "deviation_grade": calc["deviation_grade"], "ncr_id": ncr_id or current.get("ncr_id"),
            "updated_at": now,
        }, {"id": pour_id})
        return {"reconciliation_id": rec_id, "pour_id": pour_id,
                "difference_m3": num(calc["difference"], 4), "difference_percent": num(calc["percent"], 3),
                "deviation_grade": calc["deviation_grade"], "ncr_id": ncr_id,
                "requires_inspection": bool(calc["requires_inspection"]),
                "requires_reason": bool(calc["requires_reason"])}
    result = run_write(identity.customer_id, f"pour.finish:{pour_id}", data.get("idempotency_key"), _do)
    audit.log(identity, "pour.finished", resource_type="pour", resource_id=pour_id, project_id=pour["project_id"],
              category="pour", details={"volume_poured_m3": str(poured), "deviation_grade": result.get("deviation_grade"),
                                       "difference_percent": result.get("difference_percent"), "ncr_id": result.get("ncr_id")})
    if result.get("requires_inspection"):
        from .. import notifications
        notifications.role_holders_notice(identity.customer_id, pour["project_id"], "supervising_engineer",
                                           "ncr_escalation", "Major volume deviation",
                                           f"Pour {pour.get('element_name')} differs from plan by {result.get('difference_percent')}%: inspection for voids and missing concrete is required.")
    return result


def _restate_striking(t: Any, customer_id: str, pour: dict[str, Any], old_prov_id: Optional[str],
                      new_value: Decimal, resolved: dict[str, dict[str, Any]], user_id: str,
                      new_prov_id: Optional[str] = None) -> tuple[list[str], bool]:
    restated: list[str] = []
    approval_reopened = False
    assessments = t.read("striking_assessments", {"customer_id": customer_id, "pour_id": pour["id"]})
    now = now_utc().isoformat()
    existing_f4 = [r for r in t.read("formula_results", {"customer_id": customer_id, "record_id": pour["id"]})
                   if r.get("formula_key") == "formula_4"]
    last_f4_id = existing_f4[-1]["id"] if existing_f4 else None
    for a in assessments:
        if a.get("status") not in ("active", "reopened"):
            continue
        if old_prov_id and a.get("strength_provenance_id") != old_prov_id:
            continue
        if a.get("strength_source") not in ("early_strength", "recorded_result"):
            continue
        calc = formulas.formula_4(
            proposed_hours=a.get("proposed_hours") or 0, project_min_hours=a.get("project_min_hours"),
            floor_hours=decimal(a.get("floor_hours") or resolved["striking_floor_hours"]["value"]),
            strength_source=a.get("strength_source") or "none", strength_at_striking=new_value,
            designer_required=a.get("designer_required_nmm2"), special_approval_used=bool(a.get("special_approval_used")),
            resolved=resolved, strength_provenance_id=new_prov_id or old_prov_id,
        )
        new_id = "sass_" + uuid.uuid4().hex
        t.update("striking_assessments", {"status": "superseded"}, {"id": a["id"]})
        row = {k: a.get(k) for k in ("customer_id", "project_id", "pour_id", "proposed_hours", "project_min_hours",
                                     "strength_source", "strength_at_striking_nmm2", "designer_required_nmm2",
                                     "special_approval_used", "approval_request_id", "approval_id", "created_by")}
        row.update({
            "id": new_id, "floor_hours": str(calc["floor_hours"]), "h_hours": str(calc["h_hours"]),
            "strength_met": bool(calc["strength_met"]), "failed_checks_json": json.dumps(calc["failed_checks"]),
            "answer": calc["answer"], "superseded_assessment_id": a["id"], "status": "active",
            "strength_provenance_id": new_prov_id or old_prov_id,
            "reopened_for_approval": bool(a.get("special_approval_used")), "created_by": user_id, "created_at": now,
        })
        if a.get("strength_source") == "recorded_result":
            row["strength_at_striking_nmm2"] = str(new_value)
        t.insert("striking_assessments", row)
        f4_id = formulas.record_formula_result(
            t, customer_id=customer_id, project_id=pour["project_id"], record_type="pour", record_id=pour["id"],
            formula_key="formula_4", formula_text=calc["formula_text"], inputs=calc["inputs"], result=calc["result"],
            unit="hours", display={"H_hours": num(calc["h_hours"], 3), "floor_hours": num(calc["floor_hours"], 3)},
            defaults_used=calc["defaults_used"], overrides_used=calc["overrides_used"], sources=calc["sources"],
            compared=calc["compared"], is_acceptance_result=False, label="Formwork striking decision (restated)",
            created_by=user_id, supersedes_result_id=last_f4_id,
        )
        last_f4_id = f4_id
        restated.append(new_id)
        if a.get("special_approval_used") and a.get("approval_id"):
            t.update("approvals", {"status": "reopened", "reopened_for_approval": True}, {"id": a["approval_id"]})
            approval_reopened = True
    return restated, approval_reopened


@router.post("/api/pours/{pour_id}/corrections")
async def correct_pour(pour_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    data = await read_json(request)
    require_fields(data, ["field_name", "corrected_value", "reason"])
    field = data["field_name"]
    if field not in POUR_CORRECTABLE:
        raise unprocessable(f"field_name must be one of: {', '.join(POUR_CORRECTABLE)}", "field_name")
    pour = store().require_one("pours", pour_id, identity.customer_id, "pour")
    rbac.require_project_access(identity, pour["project_id"])
    if field in ("concrete_grade",):
        require_fixed(data, "concrete_grade", formulas.GRADE_LIST) if False else None
        if data["corrected_value"] not in formulas.GRADE_LIST:
            raise unprocessable(f"corrected_value must be one of: {', '.join(formulas.GRADE_LIST)}", "corrected_value")
    if field == "shape" and data["corrected_value"] not in ("rectangular", "cylindrical"):
        raise unprocessable("shape must be one of: rectangular, cylindrical", "corrected_value")
    if field == "mass_concrete" and not isinstance(data["corrected_value"], bool):
        raise unprocessable("mass_concrete must be true or false", "corrected_value")
    if field == "volume_poured_m3" and not pour.get("finished_at"):
        raise unprocessable("volume_poured_m3 can only be corrected after the pour is finished", "corrected_value")
    tz = _tz(pour["project_id"])
    new_value = data["corrected_value"]
    if field == "started_at" or field == "finished_at":
        new_value = parse_iso(new_value, "corrected_value", default_tz=tz).isoformat()
    resolved = limits.resolve_settings(identity.customer_id, pour["project_id"])
    reason = str(data["reason"]).strip()
    if not reason:
        raise unprocessable("reason is required", "reason")

    def _do(t: Any) -> dict[str, Any]:
        current = t.get("pours", pour_id)
        previous = current.get(field)
        now = now_utc().isoformat()
        patch: dict[str, Any] = {"updated_at": now}
        recalculated: dict[str, Any] = {}
        approval_reopened = False
        dimension_fields = {"shape", "length_m", "width_m", "thickness_m", "diameter_m", "height_m", "element_count", "waste_percent"}
        if field in dimension_fields:
            merged = {k: current.get(k) for k in ("shape", "length_m", "width_m", "thickness_m", "diameter_m", "height_m", "element_count", "waste_percent")}
            merged[field] = new_value
            if "waste_percent" in (field,) and new_value in (None, ""):
                merged[field] = None
            calc = formulas.formula_1(merged)
            net = calc["net_volume"]
            patch.update({"shape": merged.get("shape"), "length_m": calc["inputs"].get("length_m"),
                          "width_m": calc["inputs"].get("width_m"), "thickness_m": calc["inputs"].get("thickness_m"),
                          "diameter_m": calc["inputs"].get("diameter_m"), "height_m": calc["inputs"].get("height_m"),
                          "element_count": int(decimal(calc["inputs"]["element_count"])),
                          "waste_percent": calc["inputs"].get("waste_percent"),
                          "net_planned_volume_m3": shown(net, 3), "net_planned_volume_exact": str(net),
                          "order_volume_m3": shown(calc["order_volume"], 3) if calc["order_volume"] is not None else None})
            calc["final"] = net
            t.update("pours", patch, {"id": pour_id})
            old_f1 = [r for r in t.read("formula_results", {"customer_id": identity.customer_id, "record_id": pour_id})
                      if r.get("formula_key") == "formula_1"]
            fr_id = formulas.record_formula_result(
                t, customer_id=identity.customer_id, project_id=current["project_id"], record_type="pour",
                record_id=pour_id, formula_key="formula_1", formula_text=calc["formula_text"], inputs=calc["inputs"],
                result=calc["result"], unit="m3", display={"net_volume_display": shown(net, 3)},
                defaults_used=calc["defaults_used"], overrides_used=calc["overrides_used"], sources=calc["sources"],
                compared={}, is_acceptance_result=False, label="Planned volume before the pour (corrected)",
                created_by=identity.user_id, supersedes_result_id=old_f1[-1]["id"] if old_f1 else None,
            )
            recalculated.update({"formula_result_id": fr_id, "net_planned_volume_m3": num(net, 3)})
            pour_after = t.get("pours", pour_id)
            if pour_after.get("finished_at") and pour_after.get("volume_poured_m3") not in (None, ""):
                poured = decimal(pour_after["volume_poured_m3"], "volume_poured_m3")
                calc2 = formulas.formula_2(net, poured, resolved=resolved)
                ncr_id = _ncr_for_major_volume(t, identity, pour_after, calc2, poured) if calc2["requires_inspection"] else None
                rec_id = "rec_" + uuid.uuid4().hex
                t.insert("reconciliations", {
                    "id": rec_id, "customer_id": identity.customer_id, "pour_id": pour_id, "project_id": current["project_id"],
                    "planned_volume_m3": str(net), "volume_poured_m3": str(poured), "difference_m3": str(calc2["difference"]),
                    "difference_percent": str(calc2["percent"]), "deviation_grade": calc2["deviation_grade"],
                    "ncr_id": ncr_id, "requires_inspection": calc2["requires_inspection"], "requires_reason": calc2["requires_reason"],
                    "deviation_reason": "restated after correction", "created_by": identity.user_id, "created_at": now,
                })
                t.update("pours", {"difference_m3": str(calc2["difference"]), "difference_percent": str(calc2["percent"]),
                                   "deviation_grade": calc2["deviation_grade"],
                                   "ncr_id": ncr_id or pour_after.get("ncr_id")}, {"id": pour_id})
                recalculated.update({"reconciliation_id": rec_id, "deviation_grade": calc2["deviation_grade"],
                                     "ncr_id": ncr_id})
        elif field == "concrete_grade":
            patch["concrete_grade"] = new_value
            t.update("pours", patch, {"id": pour_id})
            readings = [r for r in t.read("temperature_readings", {"customer_id": identity.customer_id, "pour_id": pour_id})
                        if not r.get("superseded_by")]
            if readings:
                calc3 = formulas.formula_3([r["temperature_c"] for r in readings], [r["duration_hours"] for r in readings],
                                          new_value, resolved=resolved)
                old_f3 = [r for r in t.read("formula_results", {"customer_id": identity.customer_id, "record_id": pour_id})
                          if r.get("formula_key") == "formula_3"]
                old_id = old_f3[-1]["id"] if old_f3 else None
                new_id = formulas.record_formula_result(
                    t, customer_id=identity.customer_id, project_id=current["project_id"], record_type="pour",
                    record_id=pour_id, formula_key="formula_3", formula_text=calc3["formula_text"],
                    inputs=calc3["inputs"], result=calc3["result"], unit="N/mm2", display=calc3["display"],
                    defaults_used=calc3["defaults_used"], overrides_used=calc3["overrides_used"], sources=calc3["sources"],
                    compared={}, is_acceptance_result=False, label="Formwork support only; not an acceptance result",
                    created_by=identity.user_id, supersedes_result_id=old_id,
                )
                restated, approval_reopened = _restate_striking(t, identity.customer_id, current, old_id,
                                                                calc3["early_strength"], resolved, identity.user_id,
                                                                new_prov_id=new_id)
                recalculated.update({"early_strength_result_id": new_id, "restated_assessments": restated})
        elif field == "volume_poured_m3":
            poured = decimal(new_value, "corrected_value")
            if poured < 0:
                raise unprocessable("corrected_value must not be negative", "corrected_value")
            planned = decimal(current.get("net_planned_volume_exact") or current.get("net_planned_volume_m3"), "net_planned_volume_m3")
            calc2 = formulas.formula_2(planned, poured, resolved=resolved)
            t.update("pours", {"volume_poured_m3": str(poured)}, {"id": pour_id})
            pour_after = t.get("pours", pour_id)
            ncr_id = _ncr_for_major_volume(t, identity, pour_after, calc2, poured) if calc2["requires_inspection"] else None
            rec_id = "rec_" + uuid.uuid4().hex
            t.insert("reconciliations", {
                "id": rec_id, "customer_id": identity.customer_id, "pour_id": pour_id, "project_id": current["project_id"],
                "planned_volume_m3": str(planned), "volume_poured_m3": str(poured), "difference_m3": str(calc2["difference"]),
                "difference_percent": str(calc2["percent"]), "deviation_grade": calc2["deviation_grade"],
                "ncr_id": ncr_id, "requires_inspection": calc2["requires_inspection"], "requires_reason": calc2["requires_reason"],
                "deviation_reason": reason, "created_by": identity.user_id, "created_at": now,
            })
            patch.update({"volume_poured_m3": str(poured), "difference_m3": str(calc2["difference"]),
                          "difference_percent": str(calc2["percent"]), "deviation_grade": calc2["deviation_grade"],
                          "ncr_id": ncr_id or current.get("ncr_id")})
            t.update("pours", patch, {"id": pour_id})
            recalculated.update({"reconciliation_id": rec_id, "deviation_grade": calc2["deviation_grade"],
                                 "difference_m3": num(calc2["difference"], 4),
                                 "difference_percent": num(calc2["percent"], 3), "ncr_id": ncr_id})
        elif field in ("strength_at_striking_nmm2", "recorded_strength_at_striking_nmm2"):
            value = decimal(new_value, "corrected_value")
            old_fr = [r for r in t.read("formula_results", {"customer_id": identity.customer_id, "record_id": pour_id})
                      if r.get("formula_key") == "strength_at_striking_recorded"]
            old_prov = old_fr[-1]["id"] if old_fr else None
            fr_id = formulas.record_formula_result(
                t, customer_id=identity.customer_id, project_id=current["project_id"], record_type="pour",
                record_id=pour_id, formula_key="strength_at_striking_recorded",
                formula_text="Recorded strength at striking", inputs={"strength_at_striking_nmm2": str(value)},
                result={"strength_at_striking_nmm2": num(value, 2)}, unit="N/mm2",
                display={"strength_at_striking_nmm2": shown(value, 2)}, defaults_used=[], overrides_used=[],
                sources=[{"source": "recorded strength at striking, corrected with reason"}], compared={},
                is_acceptance_result=False, label="Recorded strength at striking (corrected)",
                created_by=identity.user_id, supersedes_result_id=old_prov,
            )
            restated, approval_reopened = _restate_striking(t, identity.customer_id, current, old_prov, value, resolved,
                                                            identity.user_id, new_prov_id=fr_id)
            recalculated.update({"strength_provenance_id": fr_id, "restated_assessments": restated})
        else:
            patch[field] = new_value
            t.update("pours", patch, {"id": pour_id})
        cid = "pcorr_" + uuid.uuid4().hex
        t.insert("pour_corrections", {
            "id": cid, "customer_id": identity.customer_id, "pour_id": pour_id, "field_name": field,
            "previous_value": None if previous is None else str(previous), "new_value": str(new_value),
            "reason": reason, "corrected_by": identity.user_id, "created_at": now,
            "recalculated_json": json.dumps(recalculated, default=str), "approval_reopened": bool(approval_reopened),
        })
        return {"correction_id": cid, "pour_id": pour_id, "field_name": field,
                "previous_value": previous, "new_value": new_value, "recalculated": recalculated or True,
                "approval_reopened": bool(approval_reopened)}
    result = run_write(identity.customer_id, f"pour.correction:{pour_id}", data.get("idempotency_key"), _do)
    audit.log(identity, "pour.corrected", resource_type="pour", resource_id=pour_id, project_id=pour["project_id"],
              category="pour", details={"field_name": field, "reason": reason,
                                       "approval_reopened": result.get("approval_reopened")})
    return result


@router.get("/api/pours/{pour_id}/closeout-readiness")
async def closeout_readiness(pour_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    pour = store().require_one("pours", pour_id, identity.customer_id, "pour")
    rbac.require_project_access(identity, pour["project_id"])
    cond = _closing_conditions(identity.customer_id, pour)
    missing = [k for k, v in cond.items() if not v]
    if pour.get("status") == "closed":
        return {"can_close": False, "inspection_accepted": cond["inspection_accepted"],
                "strength_accepted": cond["strength_accepted"], "all_ncrs_closed": cond["all_ncrs_closed"],
                "missing_conditions": [], "button_disabled_reason": "The pour is already closed."}
    labels = {"inspection_accepted": "inspection not accepted", "strength_accepted": "28-day strength not accepted",
              "all_ncrs_closed": "non-conformances not all closed"}
    reason = None if not missing else "Cannot close: " + "; ".join(labels[m] for m in missing) + "."
    return {"can_close": not missing, "inspection_accepted": cond["inspection_accepted"],
            "strength_accepted": cond["strength_accepted"], "all_ncrs_closed": cond["all_ncrs_closed"],
            "missing_conditions": missing, "button_disabled_reason": reason}


@router.post("/api/pours/{pour_id}/close")
async def close_pour(pour_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    data = await read_json(request)
    require_fields(data, ["note"])
    pour = store().require_one("pours", pour_id, identity.customer_id, "pour")
    actor_role = rbac.require_project_role(identity, pour["project_id"], ["supervising_engineer"])
    note = str(data["note"]).strip()

    def _do(t: Any) -> dict[str, Any]:
        current = t.get("pours", pour_id)
        if current["status"] == "closed":
            raise conflict("the pour is already closed")
        cond = _closing_conditions(identity.customer_id, current, t)
        if not all(cond.values()):
            missing = [k for k, v in cond.items() if not v]
            raise conflict("closeout conditions are not met: " + ", ".join(missing))
        same_person = rbac.same_person_decision(identity.customer_id, current["project_id"], "supervising_engineer",
                                                identity.user_id, current.get("created_by"), t)
        now = now_utc().isoformat()
        cid = "close_" + uuid.uuid4().hex
        t.insert("closures", {"id": cid, "customer_id": identity.customer_id, "pour_id": pour_id,
                              "closed_by": identity.user_id, "closed_at": now, "note": note,
                              "same_person": bool(same_person), "is_current": True})
        t.update("pours", {"status": "closed", "closure_id": cid, "updated_at": now}, {"id": pour_id})
        return {"closeout_id": cid, "pour_id": pour_id, "status": "closed", "closed_at": now,
                "closed_by": identity.user_id, "same_person": bool(same_person)}
    result = run_write(identity.customer_id, f"pour.close:{pour_id}", data.get("idempotency_key"), _do)
    audit.log(identity, "pour.closed", resource_type="pour", resource_id=pour_id, project_id=pour["project_id"],
              category="pour", details={"closure_id": result.get("closeout_id"), "same_person": result.get("same_person")})
    return result


@router.post("/api/pours/{pour_id}/reopen")
async def reopen_pour(pour_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    data = await read_json(request)
    require_fields(data, ["reason"])
    pour = store().require_one("pours", pour_id, identity.customer_id, "pour")
    rbac.require_project_role(identity, pour["project_id"], ["supervising_engineer"])
    reason = str(data["reason"]).strip()

    def _do(t: Any) -> dict[str, Any]:
        current = t.get("pours", pour_id)
        if current["status"] != "closed":
            raise conflict(f"the pour is {current['status']}; only a closed pour can be reopened")
        previous_closure = current.get("closure_id")
        now = now_utc().isoformat()
        rid = "reopen_" + uuid.uuid4().hex
        t.insert("reopenings", {"id": rid, "customer_id": identity.customer_id, "pour_id": pour_id,
                                "previous_closure_id": previous_closure, "reason": reason,
                                "reopened_by": identity.user_id, "reopened_at": now})
        if previous_closure:
            t.update("closures", {"is_current": False}, {"id": previous_closure})
        new_status = "finished" if current.get("finished_at") else "planned"
        t.update("pours", {"status": new_status, "reopened_count": int(current.get("reopened_count") or 0) + 1,
                           "updated_at": now}, {"id": pour_id})
        return {"reopening_id": rid, "pour_id": pour_id, "status": new_status,
                "previous_closure_id": previous_closure, "reason": reason}
    result = run_write(identity.customer_id, f"pour.reopen:{pour_id}", data.get("idempotency_key"), _do)
    audit.log(identity, "pour.reopened", resource_type="pour", resource_id=pour_id, project_id=pour["project_id"],
              category="pour", details={"reason": reason, "previous_closure_id": result.get("previous_closure_id")})
    return result
