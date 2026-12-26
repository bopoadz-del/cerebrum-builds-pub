"""Temperature readings, mass concrete checks, early strength, curing time, striking and over-temperature holds."""
from __future__ import annotations

import json
import uuid
from decimal import Decimal
from typing import Any, Optional

from fastapi import APIRouter, Request

from .. import audit, governance, notifications, rbac
from ..auth import get_identity, read_json, read_optional_json, person_name
from ..calculations import formulas, limits
from ..calculations.exact import decimal, num, pct, shown
from ..clock import now_utc, parse_iso, today_iso
from ..errors import conflict, forbidden, not_found, require_fields, require_fixed, unprocessable
from ..state import run_write
from ..store import store

router = APIRouter()

READING_CORRECT_FIELDS = ["temperature_c", "duration_hours", "core_temperature_c", "surface_temperature_c", "recorded_at"]


def _tz(project_id: Optional[str]) -> str:
    p = store().get("projects", project_id) if project_id else None
    return (p or {}).get("timezone") or ""


def _current_readings(customer_id: str, pour_id: str) -> list[dict[str, Any]]:
    rows = store().read("temperature_readings", {"customer_id": customer_id, "pour_id": pour_id}, order="reading_order")
    return [r for r in rows if not r.get("superseded_by")]


def _monitoring_metrics(readings: list[dict[str, Any]], mass: bool) -> dict[str, Any]:
    missing: list[str] = []
    total_hours = Decimal(0)
    diffs: list[Decimal] = []
    for i, r in enumerate(readings):
        try:
            total_hours += decimal(r.get("duration_hours") or 0)
        except Exception:
            pass
        if mass:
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
    return {"total_hours": total_hours, "max_difference_c": max(diffs) if diffs else None, "missing_values": missing,
            "monitoring_complete": complete}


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


@router.post("/api/pours/{pour_id}/temperature-readings")
async def add_temperature_readings(pour_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    data = await read_json(request)
    require_fields(data, ["temperatures_c", "duration_hours", "recorded_at"])
    pour = store().require_one("pours", pour_id, identity.customer_id, "pour")
    rbac.require_project_access(identity, pour["project_id"])
    if pour.get("status") == "closed":
        raise conflict("a closed pour takes no new work")
    if pour.get("status") in ("planned", "held") or not pour.get("started_at"):
        raise conflict("the pour has not started; temperature readings cannot be recorded yet")
    temps = data["temperatures_c"]
    durs = data["duration_hours"]
    if not isinstance(temps, list) or not temps:
        raise unprocessable("temperatures_c must be a non-empty list", "temperatures_c")
    if not isinstance(durs, list) or not durs:
        raise unprocessable("duration_hours must be a non-empty list", "duration_hours")
    if len(temps) != len(durs):
        raise unprocessable("temperatures_c and duration_hours must have the same length", "duration_hours")
    t_vals = [decimal(v, "temperatures_c") for v in temps]
    d_vals = [decimal(v, "duration_hours") for v in durs]
    for i, t in enumerate(t_vals):
        if t < Decimal("-30") or t > Decimal("100"):
            raise unprocessable(f"temperatures_c[{i}] must be from -30 to 100 degC", "temperatures_c")
    for i, d in enumerate(d_vals):
        if d <= 0:
            raise unprocessable(f"duration_hours[{i}] must be above zero", "duration_hours")
    core_list = data.get("core_temperatures_c")
    surf_list = data.get("surface_temperatures_c")
    if core_list is not None:
        if not isinstance(core_list, list):
            raise unprocessable("core_temperatures_c must be a list", "core_temperatures_c")
        if len(core_list) != len(temps):
            raise unprocessable("core_temperatures_c must have the same length as temperatures_c", "core_temperatures_c")
    if surf_list is not None:
        if not isinstance(surf_list, list):
            raise unprocessable("surface_temperatures_c must be a list", "surface_temperatures_c")
        if len(surf_list) != len(temps):
            raise unprocessable("surface_temperatures_c must have the same length as temperatures_c", "surface_temperatures_c")
    recorded_at = parse_iso(data["recorded_at"], "recorded_at", default_tz=_tz(pour["project_id"])).isoformat()
    resolved = limits.resolve_settings(identity.customer_id, pour["project_id"])
    mass = bool(pour.get("mass_concrete"))
    customer_id = identity.customer_id

    def _do(t: Any) -> dict[str, Any]:
        current_pour = t.get("pours", pour_id)
        existing = t.read("temperature_readings", {"customer_id": customer_id, "pour_id": pour_id})
        start_order = max([int(r.get("reading_order") or 0) for r in existing] + [0]) + 1
        now = now_utc().isoformat()
        ids: list[str] = []
        risks: list[dict[str, Any]] = []
        missing: list[str] = []
        any_risk = False
        diffs: list[Decimal] = []
        new_rows: list[dict[str, Any]] = []
        for i in range(len(t_vals)):
            core = None
            surf = None
            if core_list is not None and core_list[i] not in (None, ""):
                core = decimal(core_list[i], "core_temperatures_c")
                if core < Decimal("-30") or core > Decimal("100"):
                    raise unprocessable(f"core_temperatures_c[{i}] must be from -30 to 100 degC", "core_temperatures_c")
            elif core_list is None or core_list[i] in (None, ""):
                if mass:
                    missing.append(f"core_temperatures_c[{i}]")
            if surf_list is not None and surf_list[i] not in (None, ""):
                surf = decimal(surf_list[i], "surface_temperatures_c")
                if surf < Decimal("-30") or surf > Decimal("100"):
                    raise unprocessable(f"surface_temperatures_c[{i}] must be from -30 to 100 degC", "surface_temperatures_c")
            elif surf_list is None or surf_list[i] in (None, ""):
                if mass:
                    missing.append(f"surface_temperatures_c[{i}]")
            risk = False
            risk_reason = None
            difference = None
            core_exceeded = False
            diff_exceeded = False
            calc7 = None
            if mass and core is not None and surf is not None:
                calc7 = formulas.formula_7(core, surf, resolved=resolved)
                risk = bool(calc7["risk"])
                risk_reason = "; ".join(calc7["reasons"]) if calc7["reasons"] else None
                difference = calc7["difference"]
                core_exceeded = bool(calc7["core_exceeded"])
                diff_exceeded = bool(calc7["diff_exceeded"])
                diffs.append(difference)
            elif core is not None and surf is not None:
                difference = core - surf
                diffs.append(difference)
            any_risk = any_risk or risk
            rid = "temp_" + uuid.uuid4().hex
            ids.append(rid)
            row = {
                "id": rid, "customer_id": customer_id, "project_id": current_pour["project_id"], "pour_id": pour_id,
                "reading_order": start_order + i, "temperature_c": str(t_vals[i]), "duration_hours": str(d_vals[i]),
                "core_temperature_c": str(core) if core is not None else None,
                "surface_temperature_c": str(surf) if surf is not None else None,
                "recorded_at": recorded_at, "risk": risk, "risk_reason": risk_reason,
                "difference_c": str(difference) if difference is not None else None,
                "core_exceeded": core_exceeded, "diff_exceeded": diff_exceeded, "superseded_by": None,
                "supersedes_reading_id": None, "correction_reason": None, "created_by": identity.user_id,
                "created_at": now,
            }
            t.insert("temperature_readings", row)
            new_rows.append(row)
            risks.append({"reading_id": rid, "core_temperature_c": num(core, 3) if core is not None else None,
                          "surface_temperature_c": num(surf, 3) if surf is not None else None,
                          "difference_c": num(difference, 3) if difference is not None else None,
                          "risk": risk, "reason": risk_reason, "core_exceeded": core_exceeded,
                          "diff_exceeded": diff_exceeded})
            if calc7 is not None:
                formulas.record_formula_result(
                    t, customer_id=customer_id, project_id=current_pour["project_id"], record_type="pour",
                    record_id=pour_id, formula_key="formula_7", formula_text=calc7["formula_text"],
                    inputs={**calc7["inputs"], "reading_id": rid}, result=calc7["result"], unit="degC",
                    display={"difference_c": shown(difference, 3), "risk": risk}, defaults_used=calc7["defaults_used"],
                    overrides_used=calc7["overrides_used"], sources=calc7["sources"], compared=calc7["compared"],
                    is_acceptance_result=False, label=f"Mass concrete check for reading {start_order + i}",
                    created_by=identity.user_id,
                )
        all_current = [r for r in existing if not r.get("superseded_by")] + new_rows
        metrics = _monitoring_metrics(all_current, mass)
        return {"reading_ids": ids, "first_reading_id": ids[0], "sequence_start": start_order,
                "any_risk": any_risk, "risks": risks,
                "max_difference_c": num(metrics["max_difference_c"], 3) if metrics["max_difference_c"] is not None else None,
                "monitoring_complete": bool(metrics["monitoring_complete"]),
                "missing_values": missing or metrics["missing_values"]}
    result = run_write(customer_id, f"temperature.readings:{pour_id}", data.get("idempotency_key"), _do)
    audit.log(identity, "temperature.readings_recorded", resource_type="pour", resource_id=pour_id,
              project_id=pour["project_id"], category="temperature",
              details={"count": len(result.get("reading_ids") or []), "any_risk": result.get("any_risk"),
                       "max_difference_c": result.get("max_difference_c")})
    return result


@router.post("/api/temperature-readings/{reading_id}/corrections")
async def correct_temperature_reading(reading_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    data = await read_json(request)
    require_fields(data, ["field_name", "corrected_value", "reason"])
    field = data["field_name"]
    if field not in READING_CORRECT_FIELDS:
        raise unprocessable(f"field_name must be one of: {', '.join(READING_CORRECT_FIELDS)}", "field_name")
    old = store().require_one("temperature_readings", reading_id, identity.customer_id, "temperature reading")
    if old.get("superseded_by"):
        raise conflict("this reading was already corrected; correct the current reading instead")
    pour = store().require_one("pours", old["pour_id"], identity.customer_id, "pour")
    rbac.require_project_access(identity, pour["project_id"])
    reason = str(data["reason"]).strip()
    if not reason:
        raise unprocessable("reason is required", "reason")
    new_raw = data["corrected_value"]
    resolved = limits.resolve_settings(identity.customer_id, pour["project_id"])
    customer_id = identity.customer_id
    if field == "temperature_c":
        value = decimal(new_raw, "corrected_value")
        if value < Decimal("-30") or value > Decimal("100"):
            raise unprocessable("corrected_value must be from -30 to 100 degC", "corrected_value")
        new_val = value
    elif field == "duration_hours":
        value = decimal(new_raw, "corrected_value")
        if value <= 0:
            raise unprocessable("corrected_value must be above zero", "corrected_value")
        new_val = value
    elif field in ("core_temperature_c", "surface_temperature_c"):
        value = decimal(new_raw, "corrected_value")
        if value < Decimal("-30") or value > Decimal("100"):
            raise unprocessable("corrected_value must be from -30 to 100 degC", "corrected_value")
        new_val = value
    else:  # recorded_at
        new_val = parse_iso(new_raw, "corrected_value", default_tz=_tz(pour["project_id"])).isoformat()

    def _do(t: Any) -> dict[str, Any]:
        current_old = t.get("temperature_readings", reading_id)
        current_pour = t.get("pours", old["pour_id"])
        now = now_utc().isoformat()
        new_row = {k: current_old.get(k) for k in ("customer_id", "project_id", "pour_id", "reading_order",
                                                   "temperature_c", "duration_hours", "core_temperature_c",
                                                   "surface_temperature_c", "recorded_at")}
        if field == "recorded_at":
            new_row["recorded_at"] = new_val
        else:
            new_row[field] = str(new_val)
        # Recompute mass concrete check from the corrected core/surface values.
        mass = bool(current_pour.get("mass_concrete"))
        core_s = new_row.get("core_temperature_c")
        surf_s = new_row.get("surface_temperature_c")
        risk = False
        risk_reason = None
        difference = None
        core_exceeded = False
        diff_exceeded = False
        calc7 = None
        if core_s not in (None, "") and surf_s not in (None, ""):
            calc7 = formulas.formula_7(core_s, surf_s, resolved=resolved)
            difference = calc7["difference"]
            if mass:
                risk = bool(calc7["risk"])
                risk_reason = "; ".join(calc7["reasons"]) if calc7["reasons"] else None
                core_exceeded = bool(calc7["core_exceeded"])
                diff_exceeded = bool(calc7["diff_exceeded"])
        new_id = "temp_" + uuid.uuid4().hex
        t.insert("temperature_readings", {
            **new_row, "id": new_id, "risk": risk, "risk_reason": risk_reason,
            "difference_c": str(difference) if difference is not None else None,
            "core_exceeded": core_exceeded, "diff_exceeded": diff_exceeded,
            "superseded_by": None, "supersedes_reading_id": reading_id, "correction_reason": reason,
            "created_by": identity.user_id, "created_at": now,
        })
        t.update("temperature_readings", {"superseded_by": new_id}, {"id": reading_id})
        if calc7 is not None:
            previous_f7 = [r for r in t.read("formula_results", {"customer_id": customer_id, "record_id": old["pour_id"]})
                           if r.get("formula_key") == "formula_7"
                           and str(json.loads(r.get("inputs_json") or "{}").get("reading_id")) == reading_id]
            formulas.record_formula_result(
                t, customer_id=customer_id, project_id=current_pour["project_id"], record_type="pour",
                record_id=old["pour_id"], formula_key="formula_7", formula_text=calc7["formula_text"],
                inputs={**calc7["inputs"], "reading_id": new_id}, result=calc7["result"], unit="degC",
                display={"difference_c": shown(difference, 3), "risk": risk},
                defaults_used=calc7["defaults_used"], overrides_used=calc7["overrides_used"],
                sources=calc7["sources"], compared=calc7["compared"], is_acceptance_result=False,
                label=f"Mass concrete check for corrected reading {current_old.get('reading_order')}",
                created_by=identity.user_id,
                supersedes_result_id=previous_f7[-1]["id"] if previous_f7 else None,
            )
        restated_es_id = None
        restated_assessments: list[str] = []
        approval_reopened = False
        readings = [r for r in t.read("temperature_readings", {"customer_id": customer_id, "pour_id": old["pour_id"]})
                    if not r.get("superseded_by")]
        readings.sort(key=lambda r: int(r.get("reading_order") or 0))
        old_f3 = [r for r in t.read("formula_results", {"customer_id": customer_id, "record_id": old["pour_id"]})
                  if r.get("formula_key") == "formula_3"]
        if old_f3 and readings:
            calc3 = formulas.formula_3([r["temperature_c"] for r in readings], [r["duration_hours"] for r in readings],
                                      current_pour["concrete_grade"], resolved=resolved)
            old_id = old_f3[-1]["id"]
            restated_es_id = formulas.record_formula_result(
                t, customer_id=customer_id, project_id=current_pour["project_id"], record_type="pour",
                record_id=old["pour_id"], formula_key="formula_3", formula_text=calc3["formula_text"],
                inputs=calc3["inputs"], result=calc3["result"], unit="N/mm2", display=calc3["display"],
                defaults_used=calc3["defaults_used"], overrides_used=calc3["overrides_used"], sources=calc3["sources"],
                compared={}, is_acceptance_result=False, label="Formwork support only; not an acceptance result",
                created_by=identity.user_id, supersedes_result_id=old_id,
            )
            restated_assessments, approval_reopened = _restate_striking(
                t, customer_id, current_pour, old_id, calc3["early_strength"], resolved, identity.user_id,
                new_prov_id=restated_es_id)
        corr_id = "tcorr_" + uuid.uuid4().hex
        previous = current_old.get(field)
        t.insert("temperature_corrections", {
            "id": corr_id, "customer_id": customer_id, "reading_id": reading_id, "pour_id": old["pour_id"],
            "field_name": field, "previous_value": str(previous) if previous is not None else None,
            "new_value": str(new_val), "reason": reason, "corrected_by": identity.user_id, "created_at": now,
            "restated_early_strength_result_id": restated_es_id,
            "restated_assessments_json": json.dumps(restated_assessments),
            "approval_reopened": bool(approval_reopened),
        })
        return {"correction_id": corr_id, "reading_id": reading_id, "field_name": field,
                "previous_value": previous, "new_value": str(new_val),
                "restated_early_strength_result_id": restated_es_id,
                "restated_assessments": restated_assessments, "approval_reopened": bool(approval_reopened)}
    result = run_write(customer_id, f"temperature.correction:{reading_id}", data.get("idempotency_key"), _do)
    audit.log(identity, "temperature.reading_corrected", resource_type="reading", resource_id=reading_id,
              project_id=pour["project_id"], category="temperature",
              details={"field_name": field, "reason": reason, "approval_reopened": result.get("approval_reopened")})
    return result


@router.post("/api/pours/{pour_id}/early-strength")
async def early_strength(pour_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    data = await read_optional_json(request)
    pour = store().require_one("pours", pour_id, identity.customer_id, "pour")
    rbac.require_project_access(identity, pour["project_id"])
    if pour.get("status") == "closed":
        raise conflict("a closed pour takes no new work")
    readings = _current_readings(identity.customer_id, pour_id)
    if not readings:
        raise unprocessable("no temperature readings were recorded for this pour; formula 3 cannot be worked out", "temperatures_c")
    resolved = limits.resolve_settings(identity.customer_id, pour["project_id"])
    calc = formulas.formula_3([r["temperature_c"] for r in readings], [r["duration_hours"] for r in readings],
                              pour["concrete_grade"], resolved=resolved)
    customer_id = identity.customer_id

    def _do(t: Any) -> dict[str, Any]:
        current_pour = t.get("pours", pour_id)
        old = [r for r in t.read("formula_results", {"customer_id": customer_id, "record_id": pour_id})
               if r.get("formula_key") == "formula_3"]
        result_id = formulas.record_formula_result(
            t, customer_id=customer_id, project_id=current_pour["project_id"], record_type="pour", record_id=pour_id,
            formula_key="formula_3", formula_text=calc["formula_text"], inputs=calc["inputs"], result=calc["result"],
            unit="N/mm2", display=calc["display"], defaults_used=calc["defaults_used"],
            overrides_used=calc["overrides_used"], sources=calc["sources"], compared={},
            is_acceptance_result=False, label="Formwork support only; not an acceptance result",
            created_by=identity.user_id, supersedes_result_id=old[-1]["id"] if old else None,
        )
        return {"result_id": result_id, "maturity_index": num(calc["maturity_index"], 3),
                "equivalent_age_days": num(calc["equivalent_age_days"], 3),
                "strength_share": num(calc["strength_share"], 6),
                "early_strength_nmm2": num(calc["early_strength"], 1),
                "display_strength_share": pct(calc["strength_share"], 1),
                "defaults_used": calc["defaults_used"], "overrides_used": calc["overrides_used"],
                "formula": calc["formula_text"], "unit": "N/mm2", "is_acceptance_result": False,
                "label": "Formwork support only; not an acceptance result",
                "input_temperature_count": len(readings)}
    result = run_write(customer_id, f"pour.early_strength:{pour_id}", data.get("idempotency_key"), _do)
    audit.log(identity, "pour.early_strength_worked", resource_type="pour", resource_id=pour_id,
              project_id=pour["project_id"], category="formula",
              details={"result_id": result["result_id"], "early_strength_nmm2": result["early_strength_nmm2"],
                       "strength_share": result["strength_share"], "is_acceptance_result": False})
    return result


@router.post("/api/curing-time")
async def curing_time(request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    data = await read_json(request)
    require_fields(data, ["target_share"])
    if not identity.customer_id:
        raise forbidden("no organisation is set up for this account yet")
    pour_id = data.get("pour_id")
    project_id = data.get("project_id")
    pour = None
    if pour_id:
        pour = store().require_one("pours", pour_id, identity.customer_id, "pour")
        rbac.require_project_access(identity, pour["project_id"])
        if project_id and project_id != pour["project_id"]:
            raise unprocessable("project_id does not match the pour's project", "project_id")
        project_id = pour["project_id"]
    elif project_id:
        rbac.require_project(identity, project_id)
    resolved = limits.resolve_settings(identity.customer_id, project_id)
    a = resolved["maturity_a_days"]["value"]
    b = resolved["maturity_b"]["value"]
    overrides: list[dict[str, Any]] = []
    for key in ("maturity_a_days", "maturity_b"):
        if resolved[key]["from"] != "builtin":
            overrides.append({"key": key, "value": str(resolved[key]["value"]), "source": resolved[key]["source"],
                              "from": resolved[key]["from"], "version": resolved[key].get("version")})
    constants = {"a_days": num(a), "b": num(b),
                 "a_source": resolved["maturity_a_days"]["source"], "b_source": resolved["maturity_b"]["source"]}
    # Validate the share and denominator first.
    calc = formulas.formula_8(data["target_share"], a, b, overrides_used=overrides)
    r = calc["share"]
    temps_present = False
    if pour_id:
        temps_present = bool(_current_readings(identity.customer_id, pour_id))
    if temps_present:
        return {"result_id": None, "days": None, "share": num(r, 4), "constants_used": constants,
                "refused": True,
                "note": f"Temperature readings exist for pour {pour_id}: formula 8 is not an estimate there. Use POST /api/pours/{pour_id}/early-strength (formula 3).",
                "temperatures_present": True, "redirect_to_early_strength": True, "overrides_used": overrides}
    customer_id = identity.customer_id

    def _do(t: Any) -> dict[str, Any]:
        defaults, _ = limits.provenance(resolved, ["maturity_a_days", "maturity_b"])
        result_id = formulas.record_formula_result(
            t, customer_id=customer_id, project_id=project_id, record_type="curing_time", record_id=pour_id or "",
            formula_key="formula_8", formula_text=calc["formula_text"], inputs=calc["inputs"],
            result=calc["result"], unit="days", display={"days": shown(calc["days"], 2), "share": num(r, 4)},
            defaults_used=defaults, overrides_used=overrides, sources=calc["sources"], compared=calc["compared"],
            is_acceptance_result=False, label="Standard moist curing estimate (formula 8)",
            created_by=identity.user_id,
        )
        return {"result_id": result_id, "days": num(calc["days"], 2), "share": num(r, 4),
                "constants_used": constants, "refused": False,
                "note": "Formula 8 is a standard moist curing estimate; it is not an early strength from temperatures.",
                "temperatures_present": False, "redirect_to_early_strength": False, "overrides_used": overrides}
    result = run_write(customer_id, f"curing_time:{pour_id or project_id or 'general'}", data.get("idempotency_key"), _do)
    audit.log(identity, "curing_time.worked", resource_type="formula_result", resource_id=result["result_id"],
              project_id=project_id, category="formula",
              details={"target_share": str(r), "days": result["days"], "overrides_used": overrides})
    return result


@router.post("/api/pours/{pour_id}/formwork-striking")
async def formwork_striking(pour_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    data = await read_json(request)
    require_fields(data, ["proposed_hours", "strength_source"])
    require_fixed(data, "strength_source", ["early_strength", "recorded_result", "none"])
    pour = store().require_one("pours", pour_id, identity.customer_id, "pour")
    rbac.require_project_access(identity, pour["project_id"])
    if pour.get("status") == "closed":
        raise conflict("a closed pour takes no new work")
    source = data["strength_source"]
    if source == "recorded_result" and (data.get("strength_at_striking_nmm2") in (None, "")):
        raise unprocessable("strength_at_striking_nmm2 is required when strength_source is recorded_result", "strength_at_striking_nmm2")
    resolved = limits.resolve_settings(identity.customer_id, pour["project_id"])
    active = governance.active_approval(identity.customer_id, pour["project_id"], pour_id)
    special = bool(active and active.get("reference"))
    floor = resolved["striking_floor_special_hours"]["value"] if special else resolved["striking_floor_hours"]["value"]
    customer_id = identity.customer_id

    def _do(t: Any) -> dict[str, Any]:
        current_pour = t.get("pours", pour_id)
        provenance_id = None
        fc = None
        if source == "early_strength":
            early = [r for r in t.read("formula_results", {"customer_id": customer_id, "record_id": pour_id})
                     if r.get("formula_key") == "formula_3"]
            if early:
                latest = early[-1]
                res = json.loads(latest.get("result_json") or "{}")
                exact = res.get("early_strength_exact") or res.get("early_strength_nmm2")
                fc = decimal(exact, "strength_at_striking_nmm2") if exact not in (None, "") else None
                provenance_id = latest["id"]
        elif source == "recorded_result":
            fc = decimal(data["strength_at_striking_nmm2"], "strength_at_striking_nmm2")
            provenance_id = formulas.record_formula_result(
                t, customer_id=customer_id, project_id=current_pour["project_id"], record_type="pour",
                record_id=pour_id, formula_key="strength_at_striking_recorded",
                formula_text="Recorded strength at striking", inputs={"strength_at_striking_nmm2": str(fc)},
                result={"strength_at_striking_nmm2": num(fc, 2)}, unit="N/mm2",
                display={"strength_at_striking_nmm2": shown(fc, 2)}, defaults_used=[], overrides_used=[],
                sources=[{"source": "recorded strength at striking, given with its provenance"}], compared={},
                is_acceptance_result=False, label="Recorded strength at striking",
                created_by=identity.user_id,
            )
        calc = formulas.formula_4(
            proposed_hours=data["proposed_hours"], project_min_hours=data.get("project_min_hours"),
            floor_hours=floor, strength_source=source, strength_at_striking=fc,
            designer_required=data.get("designer_required_nmm2"), special_approval_used=special,
            resolved=resolved, strength_provenance_id=provenance_id,
        )
        now = now_utc().isoformat()
        previous_active = [a for a in t.read("striking_assessments", {"customer_id": customer_id, "pour_id": pour_id})
                           if a.get("status") in ("active", "reopened")]
        previous_id = previous_active[-1]["id"] if previous_active else None
        for a in previous_active:
            t.update("striking_assessments", {"status": "superseded"}, {"id": a["id"]})
        aid = "sass_" + uuid.uuid4().hex
        t.insert("striking_assessments", {
            "id": aid, "customer_id": customer_id, "project_id": current_pour["project_id"], "pour_id": pour_id,
            "proposed_hours": str(data["proposed_hours"]),
            "project_min_hours": str(data["project_min_hours"]) if data.get("project_min_hours") not in (None, "") else None,
            "strength_source": source, "strength_at_striking_nmm2": str(fc) if fc is not None else None,
            "designer_required_nmm2": str(data["designer_required_nmm2"]) if data.get("designer_required_nmm2") not in (None, "") else None,
            "floor_hours": str(calc["floor_hours"]), "h_hours": str(calc["h_hours"]),
            "strength_met": bool(calc["strength_met"]), "failed_checks_json": json.dumps(calc["failed_checks"]),
            "answer": calc["answer"], "strength_provenance_id": provenance_id,
            "special_approval_used": bool(special),
            "approval_request_id": (active or {}).get("approval_request_id") if active else None,
            "approval_id": (active or {}).get("id") if active else None,
            "superseded_assessment_id": previous_id, "status": "active", "reopened_for_approval": False,
            "created_by": identity.user_id, "created_at": now,
        })
        formulas.record_formula_result(
            t, customer_id=customer_id, project_id=current_pour["project_id"], record_type="pour", record_id=pour_id,
            formula_key="formula_4", formula_text=calc["formula_text"], inputs=calc["inputs"], result=calc["result"],
            unit="hours", display={"H_hours": num(calc["h_hours"], 3), "floor_hours": num(calc["floor_hours"], 3)},
            defaults_used=calc["defaults_used"], overrides_used=calc["overrides_used"], sources=calc["sources"],
            compared=calc["compared"], is_acceptance_result=False, label="Formwork striking decision",
            created_by=identity.user_id,
        )
        return {"assessment_id": aid, "H_hours": num(calc["h_hours"], 3), "floor_hours": num(calc["floor_hours"], 3),
                "strength_met": bool(calc["strength_met"]), "failed_checks": calc["failed_checks"],
                "answer": calc["answer"], "strength_source": source, "strength_provenance_id": provenance_id,
                "special_approval_used": bool(special), "superseded_assessment_id": previous_id}
    result = run_write(customer_id, f"pour.formwork_striking:{pour_id}", data.get("idempotency_key"), _do)
    audit.log(identity, "pour.formwork_striking_assessed", resource_type="pour", resource_id=pour_id,
              project_id=pour["project_id"], category="striking",
              details={"assessment_id": result["assessment_id"], "H_hours": result["H_hours"],
                       "strength_met": result["strength_met"], "special_approval_used": result["special_approval_used"]})
    return result


@router.post("/api/pours/{pour_id}/striking-approval-requests")
async def request_striking_approval(pour_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    data = await read_json(request)
    require_fields(data, ["reason"])
    pour = store().require_one("pours", pour_id, identity.customer_id, "pour")
    rbac.require_project_access(identity, pour["project_id"])
    if pour.get("status") == "closed":
        raise conflict("a closed pour takes no new work")
    hours = data.get("expires_in_hours", 24)
    if isinstance(hours, bool) or not isinstance(hours, (int, float)) or hours <= 0 or hours > 720:
        raise unprocessable("expires_in_hours must be a positive number of hours, at most 720", "expires_in_hours")
    req = governance.create_request(identity.customer_id, pour["project_id"], pour_id, governance.STRIKING_ACTION,
                                    identity.user_id, data["reason"], float(hours), "supervising_engineer")
    audit.log(identity, "striking.approval_requested", resource_type="approval_request", resource_id=req["id"],
              project_id=pour["project_id"], category="striking", details={"reason": req["reason"], "expires_at": req["expires_at"]})
    return {"approval_request_id": req["id"], "status": "pending", "proposer_id": identity.user_id,
            "expires_at": req["expires_at"]}


@router.post("/api/striking-approval-requests/{approval_request_id}/decide")
async def decide_striking_approval(approval_request_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    data = await read_json(request)
    require_fields(data, ["decision", "reference"])
    require_fixed(data, "decision", ["APPROVED", "REJECTED"])
    req = store().require_one("approval_requests", approval_request_id, identity.customer_id, "approval request")
    rbac.require_project_role(identity, req["project_id"], ["supervising_engineer"])
    same_person = False
    if str(req.get("requester_id")) == str(identity.user_id):
        if rbac.other_role_holder_exists(identity.customer_id, req["project_id"], "supervising_engineer", identity.user_id):
            raise forbidden("the requester may not decide their own approval request while another supervising engineer exists")
        same_person = True
    approval = governance.decide_request(identity.customer_id, approval_request_id, data["decision"],
                                         identity.user_id, data["reference"], data.get("note"), same_person)
    status = "active" if data["decision"] == "APPROVED" else "rejected"
    audit.log(identity, "striking.approval_decided", resource_type="approval", resource_id=approval["id"],
              project_id=req["project_id"], category="striking",
              details={"decision": data["decision"], "reference": approval["reference"], "same_person": same_person})
    return {"approval_id": approval["id"], "status": status, "reference": approval["reference"],
            "decider_id": identity.user_id, "same_person": bool(same_person), "expires_at": approval.get("expires_at")}


@router.post("/api/approvals/{approval_id}/withdraw")
async def withdraw_approval(approval_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    data = await read_json(request)
    require_fields(data, ["reason"])
    approval = store().require_one("approvals", approval_id, identity.customer_id, "approval")
    rbac.require_project(identity, approval["project_id"])
    roles = set(rbac.roles_on_project(identity, approval["project_id"]))
    if not (rbac.is_admin(identity) or "supervising_engineer" in roles or str(approval.get("approved_by")) == str(identity.user_id)):
        raise forbidden("only the approver, a supervising engineer or an administrator may withdraw this approval")
    result = governance.withdraw(approval_id, identity.customer_id, identity.user_id, data["reason"])
    restated: list[str] = []
    with store().transaction() as t:
        for a in t.read("striking_assessments", {"customer_id": identity.customer_id, "pour_id": approval.get("pour_id")}):
            if a.get("status") in ("active", "reopened") and (a.get("approval_id") == approval_id or a.get("special_approval_used")):
                t.update("striking_assessments", {"status": "reopened", "reopened_for_approval": True}, {"id": a["id"]})
                restated.append(a["id"])
    audit.log(identity, "approval.withdrawn", resource_type="approval", resource_id=approval_id,
              project_id=approval["project_id"], category="striking",
              details={"reason": data["reason"], "restated_assessments": restated})
    return {**result, "restated_assessments": restated}


@router.post("/api/pours/{pour_id}/temperature-exceedance")
async def record_temperature_exceedance(pour_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    data = await read_json(request)
    require_fields(data, ["arrival_temperature_c", "limit_temperature_c", "limit_source"])
    pour = store().require_one("pours", pour_id, identity.customer_id, "pour")
    rbac.require_project_access(identity, pour["project_id"])
    if pour.get("status") == "closed":
        raise conflict("a closed pour takes no new work")
    arrival = decimal(data["arrival_temperature_c"], "arrival_temperature_c")
    limit_t = decimal(data["limit_temperature_c"], "limit_temperature_c")
    if arrival <= limit_t:
        raise unprocessable("arrival_temperature_c must be above limit_temperature_c for an exceedance", "arrival_temperature_c")
    if not isinstance(data["limit_source"], str) or not data["limit_source"].strip():
        raise unprocessable("limit_source is required", "limit_source")
    project = store().get("projects", pour["project_id"]) or {}
    authorised_role = project.get("authorised_exceedance_role")
    authority_source = project.get("authorised_exceedance_role_source")
    customer_id = identity.customer_id

    def _do(t: Any) -> dict[str, Any]:
        current_pour = t.get("pours", pour_id)
        eid = "exc_" + uuid.uuid4().hex
        hold_id = "hold_" + uuid.uuid4().hex
        now = now_utc().isoformat()
        t.insert("temperature_exceedances", {
            "id": eid, "customer_id": customer_id, "project_id": current_pour["project_id"], "pour_id": pour_id,
            "hold_id": hold_id, "arrival_temperature_c": str(arrival), "limit_temperature_c": str(limit_t),
            "limit_source": data["limit_source"].strip(), "status": "hold", "authorised_role": authorised_role,
            "authority_source": authority_source, "requires_decision": True,
            "concrete_discharged_as_accepted": False, "reported_by": identity.user_id, "created_at": now,
            "decided_by": None, "decided_at": None, "decider_role": None, "decision_reason": None,
            "decision_reference": None, "same_person": False, "decision_id": None,
        })
        t.update("pours", {"over_temperature_hold": True,
                           "hold_reason": current_pour.get("hold_reason") or "over-temperature arrival hold",
                           "updated_at": now}, {"id": pour_id})
        return {"exceedance_id": eid, "hold_id": hold_id, "pour_status": current_pour["status"],
                "requires_decision": True, "authority_source": authority_source,
                "authorised_role": authorised_role, "concrete_discharged_as_accepted": False}
    result = run_write(customer_id, f"temperature.exceedance:{pour_id}", data.get("idempotency_key"), _do)
    audit.log(identity, "temperature.exceedance_hold", resource_type="temperature_exceedance",
              resource_id=result["exceedance_id"], project_id=pour["project_id"], category="temperature",
              details={"arrival_temperature_c": str(arrival), "limit_temperature_c": str(limit_t),
                       "limit_source": data["limit_source"], "authorised_role": authorised_role})
    return result


@router.post("/api/temperature-exceedances/{exceedance_id}/decision")
async def decide_temperature_exceedance(exceedance_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    data = await read_json(request)
    require_fields(data, ["decision", "decider_role", "reason", "reference"])
    require_fixed(data, "decision", ["RELEASE", "REFUSE"])
    require_fixed(data, "decider_role", rbac.PROJECT_ROLES)
    exc = store().require_one("temperature_exceedances", exceedance_id, identity.customer_id, "temperature exceedance")
    rbac.require_project(identity, exc["project_id"])
    roles = set(rbac.roles_on_project(identity, exc["project_id"]))
    if rbac.is_admin(identity):
        roles |= set(rbac.PROJECT_ROLES)
    if data["decider_role"] not in roles:
        raise forbidden(f"the signed-in person does not hold the {data['decider_role']} role on this project")
    project = store().get("projects", exc["project_id"]) or {}
    named_role = project.get("authorised_exceedance_role")
    if named_role and data["decider_role"] != named_role:
        raise forbidden(f"the project's documents name {named_role} as authorised to decide a temperature exceedance")
    if exc.get("status") != "hold":
        raise conflict(f"this exceedance is already {exc.get('status')}; a second decision is refused")
    same_person = False
    if str(exc.get("reported_by")) == str(identity.user_id):
        if rbac.other_role_holder_exists(identity.customer_id, exc["project_id"], data["decider_role"], identity.user_id):
            raise forbidden("the requester may not decide their own exceedance while another holder of the role exists")
        same_person = True
    reason = str(data["reason"]).strip()
    reference = str(data["reference"]).strip()
    customer_id = identity.customer_id
    decider_name = person_name(identity.user_id)

    def _do(t: Any) -> dict[str, Any]:
        current = t.get("temperature_exceedances", exceedance_id)
        if current.get("status") != "hold":
            raise conflict(f"this exceedance is already {current.get('status')}; a second decision is refused")
        did = "edec_" + uuid.uuid4().hex
        now = now_utc().isoformat()
        released = data["decision"] == "RELEASE"
        new_status = "released" if released else "refused"
        t.insert("exceedance_decisions", {
            "id": did, "customer_id": customer_id, "exceedance_id": exceedance_id, "pour_id": current["pour_id"],
            "decision": data["decision"], "decider_id": identity.user_id, "decider_name": decider_name,
            "decider_role": data["decider_role"], "reason": reason, "reference": reference,
            "same_person": bool(same_person), "authority_recorded_by_person": True, "created_at": now,
        })
        t.update("temperature_exceedances", {
            "status": new_status, "decided_by": identity.user_id, "decided_at": now,
            "decider_role": data["decider_role"], "decision_reason": reason, "decision_reference": reference,
            "same_person": bool(same_person), "decision_id": did,
            "concrete_discharged_as_accepted": bool(released),
        }, {"id": exceedance_id})
        pour = t.get("pours", current["pour_id"])
        patch: dict[str, Any] = {"updated_at": now}
        if released:
            remaining = [e for e in t.read("temperature_exceedances", {"customer_id": customer_id, "pour_id": current["pour_id"]})
                         if e["id"] != exceedance_id and e.get("status") == "hold"]
            patch["over_temperature_hold"] = bool(remaining)
            if not remaining and pour.get("hold_reason") == "over-temperature arrival hold":
                patch["hold_reason"] = None
        else:
            patch["hold_reason"] = "over-temperature arrival refused"
        t.update("pours", patch, {"id": current["pour_id"]})
        return {"decision_id": did, "status": new_status, "pour_status": t.get("pours", current["pour_id"])["status"],
                "authority_recorded_by_person": True, "decider_name": decider_name,
                "same_person": bool(same_person)}
    result = run_write(customer_id, f"temperature.exceedance_decision:{exceedance_id}", data.get("idempotency_key"), _do)
    audit.log(identity, "temperature.exceedance_decided", resource_type="temperature_exceedance",
              resource_id=exceedance_id, project_id=exc["project_id"], category="temperature",
              details={"decision": data["decision"], "decider_role": data["decider_role"], "reason": reason,
                       "reference": reference, "same_person": same_person})
    return result
