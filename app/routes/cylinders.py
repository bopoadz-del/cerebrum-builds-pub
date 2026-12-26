"""Cylinder strength tests (formula 5), corrections and 28-day acceptance (formula 6)."""
from __future__ import annotations

import json
import re
import uuid
from datetime import date
from decimal import Decimal
from typing import Any, Optional

from fastapi import APIRouter, Request

from .. import audit, notifications, rbac
from ..auth import get_identity, read_json, read_optional_json
from ..calculations import formulas, limits
from ..calculations.exact import decimal, num, shown
from ..clock import now_utc, parse_iso, today_iso
from ..errors import conflict, not_found, require_fields, require_fixed, unprocessable
from ..state import run_write
from ..store import store

router = APIRouter()


def _tz(project_id: Optional[str], t: Any = None) -> str:
    reader = t if t is not None else store()
    p = reader.get("projects", project_id) if project_id else None
    return (p or {}).get("timezone") or ""


def _parse_specimens(sample: dict[str, Any], tz: str) -> tuple[list[dict[str, Any]], bool, bool]:
    specimens = sample.get("specimens")
    if not isinstance(specimens, list) or not specimens:
        raise unprocessable("each sample needs a non-empty specimens list", "samples")
    out = []
    d_default = False
    h_default = False
    for j, spec in enumerate(specimens):
        if not isinstance(spec, dict):
            raise unprocessable(f"specimens[{j}] must be an object", "samples")
        load = decimal(spec.get("failure_load_kn"), "failure_load_kn")
        if load <= 0:
            raise unprocessable(f"specimens[{j}].failure_load_kn must be above zero", "samples")
        if spec.get("diameter_mm") in (None, ""):
            d = Decimal("150")
            d_default = True
        else:
            d = decimal(spec.get("diameter_mm"), "diameter_mm")
        if d < Decimal("100") or d > Decimal("300"):
            raise unprocessable(f"specimens[{j}].diameter_mm must be from 100 to 300 mm", "samples")
        if spec.get("height_mm") in (None, ""):
            h = Decimal("300")
            h_default = True
        else:
            h = decimal(spec.get("height_mm"), "height_mm")
        if h <= 0:
            raise unprocessable(f"specimens[{j}].height_mm must be above zero", "samples")
        out.append({"failure_load_kn": str(load), "diameter_mm": str(d), "height_mm": str(h)})
    # Specimen-count rule for the accepted diameters.
    diameters = [decimal(s["diameter_mm"]) for s in out]
    heights = [decimal(s["height_mm"]) for s in out]
    needs_three = any(d < Decimal("150") for d in diameters) or any(
        d == Decimal("100") and h == Decimal("200") for d, h in zip(diameters, heights))
    minimum = 3 if needs_three else 2
    if len(out) < minimum:
        raise unprocessable(f"a strength test needs at least {minimum} cylinders for this diameter/height; one cylinder is never a test", "samples")
    return out, d_default, h_default


def _strength_of_sample(specimens: list[dict[str, Any]]) -> tuple[list[Decimal], Decimal, bool]:
    strengths = []
    d_default = False
    h_default = False
    for s in specimens:
        calc = formulas.formula_5(s["failure_load_kn"], s.get("diameter_mm"))
        strengths.append(calc["strength"])
        d_default = d_default or calc["diameter_default_used"]
    average = sum(strengths, Decimal(0)) / Decimal(len(strengths))
    return strengths, average, d_default


def _test_history(test: dict[str, Any]) -> list[dict[str, Any]]:
    st = store()
    root = test
    seen = set()
    while root.get("supersedes_test_id") and root["id"] not in seen:
        seen.add(root["id"])
        prev = st.get("cylinder_tests", root["supersedes_test_id"])
        if not prev:
            break
        root = prev
    chain = [root]
    current = root
    seen2 = {root["id"]}
    while current.get("superseded_by") and current["superseded_by"] not in seen2:
        nxt = st.get("cylinder_tests", current["superseded_by"])
        if not nxt:
            break
        chain.append(nxt)
        seen2.add(nxt["id"])
        current = nxt
    return [{
        "test_id": c["id"], "version": c.get("version"), "average_strength_nmm2": float(c.get("average_strength_nmm2") or 0),
        "specimen_strengths": json.loads(c.get("specimen_strengths_json") or "[]"),
        "correction_field": c.get("correction_field"), "correction_reason": c.get("correction_reason"),
        "is_current": not bool(c.get("is_superseded")), "created_at": c.get("created_at"),
    } for c in chain]


def _latest_acceptance_status(pour_id: str) -> Optional[str]:
    rows = store().read("strength_acceptances", {"pour_id": pour_id}, order="created_at")
    return rows[-1]["status"] if rows else None


def _run_acceptance(t: Any, identity: Any, pour: dict[str, Any], resolved: dict[str, dict[str, Any]]) -> dict[str, Any]:
    from .nonconformances import create_ncr_record
    customer_id = identity.customer_id
    tests = [r for r in t.read("cylinder_tests", {"customer_id": customer_id, "pour_id": pour["id"]})
             if not r.get("is_superseded")]
    grade = pour["concrete_grade"]
    calc = formulas.formula_6(tests, grade, resolved=resolved)
    ncr_id = None
    if calc["status"] == "not accepted":
        ncr = create_ncr_record(
            t, customer_id=customer_id, project_id=pour["project_id"], pour_id=pour["id"],
            created_by=identity.user_id, location=pour.get("location") or "UNKNOWN",
            requirement_quoted=(f"28-day cylinder strength for grade {grade}: three-test average >= {num(calc['fck'])} N/mm2 "
                                f"and each single test >= {num(calc['min_single_allowed'], 2)} N/mm2"),
            observation_date=today_iso(_tz(pour["project_id"], t)),
            observation_text=(f"Strength acceptance not accepted: rolling average {num(calc['rolling_average'], 2) if calc['rolling_average'] is not None else 'not available'} N/mm2, "
                              f"failing test ids: {', '.join(calc['failing_test_ids']) or 'average below fck'}"),
            defect_type="Strength not accepted", work_type="Concrete", supplier_name="UNKNOWN",
        )
        ncr_id = ncr["id"]
    aid = "acc_" + uuid.uuid4().hex
    now = now_utc().isoformat()
    t.insert("strength_acceptances", {
        "id": aid, "customer_id": customer_id, "project_id": pour["project_id"], "pour_id": pour["id"],
        "grade": grade, "status": calc["status"],
        "rolling_average": str(calc["rolling_average"]) if calc["rolling_average"] is not None else None,
        "check1_pass": bool(calc["check1_pass"]), "check2_pass": bool(calc["check2_pass"]),
        "failing_test_ids_json": json.dumps(calc["failing_test_ids"]), "ncr_id": ncr_id,
        "min_single_allowed": str(calc["min_single_allowed"]), "tests_count": int(calc["tests_count"]),
        "created_by": identity.user_id, "created_at": now,
    })
    formulas.record_formula_result(
        t, customer_id=customer_id, project_id=pour["project_id"], record_type="pour", record_id=pour["id"],
        formula_key="formula_6", formula_text=calc["formula_text"], inputs=calc["inputs"], result=calc["result"],
        unit="N/mm2", display={"rolling_average": num(calc["rolling_average"], 2) if calc["rolling_average"] is not None else None,
                               "min_single_allowed": num(calc["min_single_allowed"], 2)},
        defaults_used=calc["defaults_used"], overrides_used=calc["overrides_used"], sources=calc["sources"],
        compared=calc["compared"], is_acceptance_result=True, label="28-day strength acceptance",
        created_by=identity.user_id,
    )
    return {"acceptance_id": aid, "status": calc["status"],
            "rolling_average": num(calc["rolling_average"], 2) if calc["rolling_average"] is not None else None,
            "check1_pass": bool(calc["check1_pass"]), "check2_pass": bool(calc["check2_pass"]),
            "failing_test_ids": calc["failing_test_ids"], "ncr_id": ncr_id,
            "min_single_allowed": num(calc["min_single_allowed"], 2), "tests_count": int(calc["tests_count"])}


@router.post("/api/pours/{pour_id}/cylinder-tests")
async def create_cylinder_tests(pour_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    data = await read_json(request)
    require_fields(data, ["grade", "specimen_type", "samples"])
    require_fixed(data, "grade", formulas.GRADE_LIST)
    require_fixed(data, "specimen_type", ["cylinder"])
    pour = store().require_one("pours", pour_id, identity.customer_id, "pour")
    rbac.require_project_access(identity, pour["project_id"])
    if pour.get("status") == "closed":
        raise conflict("a closed pour takes no new work")
    if pour.get("status") in ("planned", "held") or not pour.get("started_at"):
        raise conflict("the pour has not started; cylinder tests cannot be recorded yet")
    tz = _tz(pour["project_id"])
    samples = data["samples"]
    if not isinstance(samples, list) or not samples:
        raise unprocessable("samples must be a non-empty list", "samples")
    today = date.fromisoformat(today_iso(tz))
    parsed_samples = []
    for i, sample in enumerate(samples):
        if not isinstance(sample, dict):
            raise unprocessable(f"samples[{i}] must be an object", "samples")
        try:
            sd = date.fromisoformat(str(sample.get("sampling_date"))[:10])
        except Exception:
            raise unprocessable(f"samples[{i}].sampling_date must be an ISO date", "samples")
        if sd > today:
            raise unprocessable("sampling_date must not be in the future", "samples")
        age = sample.get("age_days")
        if isinstance(age, bool) or not isinstance(age, int) or not 1 <= age <= 365:
            raise unprocessable(f"samples[{i}].age_days must be a whole number of days", "samples")
        specimens, d_def, h_def = _parse_specimens(sample, tz)
        strengths, avg, _ = _strength_of_sample(specimens)
        parsed_samples.append({"sampling_date": sd.isoformat(), "age_days": age, "specimens": specimens,
                               "specimen_strengths": strengths, "average": avg, "diameter_default": d_def,
                               "height_default": h_def})
    customer_id = identity.customer_id
    grade = data["grade"]

    def _do(t: Any) -> dict[str, Any]:
        current_pour = t.get("pours", pour_id)
        ids = []
        averages = []
        total_specimens = 0
        any_d_default = False
        any_h_default = False
        now = now_utc().isoformat()
        for sample in parsed_samples:
            tid = "ct_" + uuid.uuid4().hex
            strengths = sample["specimen_strengths"]
            avg = sample["average"]
            t.insert("cylinder_tests", {
                "id": tid, "customer_id": customer_id, "project_id": current_pour["project_id"], "pour_id": pour_id,
                "grade": grade, "specimen_type": "cylinder", "sampling_date": sample["sampling_date"],
                "age_days": sample["age_days"], "average_strength_nmm2": shown(avg, 2), "average_exact": str(avg),
                "specimen_strengths_json": json.dumps([num(s, 2) for s in strengths]),
                "specimens_json": json.dumps(sample["specimens"]), "specimen_count": len(sample["specimens"]),
                "diameter_default_used": bool(sample["diameter_default"]),
                "height_default_used": bool(sample["height_default"]),
                "is_superseded": False, "supersedes_test_id": None, "superseded_by": None, "version": 1,
                "correction_field": None, "correction_reason": None, "created_by": identity.user_id, "created_at": now,
            })
            defaults = []
            if sample["diameter_default"]:
                defaults.append({"key": "diameter_mm", "value": "150", "source": "ASTM C39 standard cylinder (formula 5)"})
            if sample["height_default"]:
                defaults.append({"key": "height_mm", "value": "300", "source": "ASTM C39 standard cylinder"})
            formulas.record_formula_result(
                t, customer_id=customer_id, project_id=current_pour["project_id"], record_type="cylinder_test",
                record_id=tid, formula_key="formula_5", formula_text=formulas.FORMULA_5,
                inputs={"specimens": sample["specimens"]},
                result={"specimen_strengths": [num(s, 2) for s in strengths], "average_strength_nmm2": num(avg, 2)},
                unit="N/mm2", display={"average_strength_nmm2": shown(avg, 2)}, defaults_used=defaults,
                overrides_used=[], sources=[{"key": "formula_5", "source": "document:3_FORMULAS_CONCRETE_POURS.md, formula 5"}],
                compared={}, is_acceptance_result=False, label="Strength of one cylinder sample",
                created_by=identity.user_id,
            )
            ids.append(tid)
            averages.append(num(avg, 2))
            total_specimens += len(sample["specimens"])
            any_d_default = any_d_default or sample["diameter_default"]
            any_h_default = any_h_default or sample["height_default"]
        return {"test_ids": ids, "first_test_id": ids[0], "averages": averages,
                "specimen_count_total": total_specimens, "diameter_default_used": any_d_default,
                "height_default_used": any_h_default, "cube_or_core_refused": False}
    result = run_write(customer_id, f"cylinder.create:{pour_id}", data.get("idempotency_key"), _do)
    audit.log(identity, "cylinder.tests_recorded", resource_type="pour", resource_id=pour_id,
              project_id=pour["project_id"], category="cylinder",
              details={"grade": grade, "test_ids": result["test_ids"], "averages": result["averages"]})
    return result


@router.get("/api/cylinder-tests/{test_id}")
async def read_cylinder_test(test_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    test = store().require_one("cylinder_tests", test_id, identity.customer_id, "cylinder test")
    rbac.require_project_access(identity, test["project_id"])
    return {
        "test_id": test["id"], "pour_id": test.get("pour_id"), "grade": test.get("grade"),
        "sampling_date": test.get("sampling_date"), "age_days": test.get("age_days"),
        "average_strength_nmm2": float(test.get("average_strength_nmm2") or 0),
        "specimen_strengths": json.loads(test.get("specimen_strengths_json") or "[]"),
        "correction_history": _test_history(test),
        "acceptance_status": _latest_acceptance_status(test.get("pour_id")) or "not assessed",
    }


def _new_version_values(test: dict[str, Any], field: str, corrected: Any, tz: str) -> tuple[list[dict[str, Any]], str, str, Any, Any]:
    specimens = json.loads(test.get("specimens_json") or "[]")
    sampling_date = test.get("sampling_date")
    age_days = test.get("age_days")
    grade = test.get("grade")
    old_value: Any = None
    m = re.fullmatch(r"failure_load_kn_(\d+)", field)
    if field == "failure_load_kn":
        m = re.fullmatch(r"failure_load_kn_(\d+)", "failure_load_kn_1")
    if m:
        idx = int(m.group(1)) - 1
        if idx < 0 or idx >= len(specimens):
            raise unprocessable(f"field_name {field} refers to a specimen that does not exist", "field_name")
        old_value = specimens[idx].get("failure_load_kn")
        value = decimal(corrected, "corrected_value")
        if value <= 0:
            raise unprocessable("corrected_value for failure load must be above zero", "corrected_value")
        specimens[idx]["failure_load_kn"] = str(value)
    elif re.fullmatch(r"diameter_mm(_\d+)?", field):
        idx = int(field.split("_")[-1]) - 1 if field.count("_") == 2 else 0
        if idx < 0 or idx >= len(specimens):
            raise unprocessable(f"field_name {field} refers to a specimen that does not exist", "field_name")
        old_value = specimens[idx].get("diameter_mm")
        value = decimal(corrected, "corrected_value")
        if value < 100 or value > 300:
            raise unprocessable("diameter_mm must be from 100 to 300 mm", "corrected_value")
        specimens[idx]["diameter_mm"] = str(value)
    elif re.fullmatch(r"height_mm(_\d+)?", field):
        idx = int(field.split("_")[-1]) - 1 if field.count("_") == 2 else 0
        if idx < 0 or idx >= len(specimens):
            raise unprocessable(f"field_name {field} refers to a specimen that does not exist", "field_name")
        old_value = specimens[idx].get("height_mm")
        value = decimal(corrected, "corrected_value")
        if value <= 0:
            raise unprocessable("height_mm must be above zero", "corrected_value")
        specimens[idx]["height_mm"] = str(value)
    elif field == "sampling_date":
        try:
            d = date.fromisoformat(str(corrected)[:10])
        except Exception:
            raise unprocessable("corrected_value must be an ISO date", "corrected_value")
        if d > date.fromisoformat(today_iso(tz)):
            raise unprocessable("sampling_date must not be in the future", "corrected_value")
        old_value = sampling_date
        sampling_date = d.isoformat()
    elif field == "age_days":
        if isinstance(corrected, bool) or not isinstance(corrected, int) or not 1 <= corrected <= 365:
            raise unprocessable("corrected_value for age_days must be a whole number of days", "corrected_value")
        old_value = age_days
        age_days = corrected
    elif field == "grade":
        if corrected not in formulas.GRADE_LIST:
            raise unprocessable(f"corrected_value for grade must be one of: {', '.join(formulas.GRADE_LIST)}", "corrected_value")
        old_value = grade
        grade = corrected
    else:
        raise unprocessable("field_name must be failure_load_kn_<n>, diameter_mm_<n>, height_mm_<n>, sampling_date, age_days or grade", "field_name")
    return specimens, sampling_date, grade, old_value, age_days


@router.post("/api/cylinder-tests/{test_id}/corrections")
async def correct_cylinder_test(test_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    data = await read_json(request)
    require_fields(data, ["field_name", "corrected_value", "reason"])
    test = store().require_one("cylinder_tests", test_id, identity.customer_id, "cylinder test")
    if test.get("is_superseded"):
        raise conflict("this test version was already corrected; correct the current version")
    pour = store().require_one("pours", test["pour_id"], identity.customer_id, "pour")
    rbac.require_project_access(identity, pour["project_id"])
    tz = _tz(pour["project_id"])
    reason = str(data["reason"]).strip()
    if not reason:
        raise unprocessable("reason is required", "reason")
    specimens, sampling_date, grade, old_value, age_days = _new_version_values(test, data["field_name"], data["corrected_value"], tz)
    strengths, avg, _ = _strength_of_sample(specimens)
    resolved = limits.resolve_settings(identity.customer_id, pour["project_id"])
    customer_id = identity.customer_id

    def _do(t: Any) -> dict[str, Any]:
        current = t.get("cylinder_tests", test_id)
        if current.get("is_superseded"):
            raise conflict("this test version was already corrected; correct the current version")
        now = now_utc().isoformat()
        new_id = "ct_" + uuid.uuid4().hex
        t.insert("cylinder_tests", {
            "id": new_id, "customer_id": customer_id, "project_id": current["project_id"], "pour_id": current["pour_id"],
            "grade": grade, "specimen_type": "cylinder", "sampling_date": sampling_date, "age_days": age_days,
            "average_strength_nmm2": shown(avg, 2), "average_exact": str(avg),
            "specimen_strengths_json": json.dumps([num(s, 2) for s in strengths]),
            "specimens_json": json.dumps(specimens), "specimen_count": len(specimens),
            "diameter_default_used": bool(current.get("diameter_default_used")) and data["field_name"].startswith("diameter"),
            "height_default_used": bool(current.get("height_default_used")) and data["field_name"].startswith("height"),
            "is_superseded": False, "supersedes_test_id": test_id, "superseded_by": None,
            "version": int(current.get("version") or 1) + 1, "correction_field": data["field_name"],
            "correction_reason": reason, "created_by": identity.user_id, "created_at": now,
        })
        t.update("cylinder_tests", {"is_superseded": True, "superseded_by": new_id}, {"id": test_id})
        old_fr = [r for r in t.read("formula_results", {"customer_id": customer_id, "record_type": "cylinder_test", "record_id": test_id})
                  if r.get("formula_key") == "formula_5"]
        formulas.record_formula_result(
            t, customer_id=customer_id, project_id=current["project_id"], record_type="cylinder_test",
            record_id=new_id, formula_key="formula_5", formula_text=formulas.FORMULA_5,
            inputs={"specimens": specimens},
            result={"specimen_strengths": [num(s, 2) for s in strengths], "average_strength_nmm2": num(avg, 2)},
            unit="N/mm2", display={"average_strength_nmm2": shown(avg, 2)}, defaults_used=[], overrides_used=[],
            sources=[{"key": "formula_5", "source": "document:3_FORMULAS_CONCRETE_POURS.md, formula 5"}],
            compared={}, is_acceptance_result=False, label="Strength of one cylinder sample (corrected)",
            created_by=identity.user_id, supersedes_result_id=old_fr[-1]["id"] if old_fr else None,
        )
        correction_id = "ctcorr_" + uuid.uuid4().hex
        t.insert("cylinder_test_corrections", {
            "id": correction_id, "customer_id": customer_id, "test_id": test_id, "new_test_id": new_id,
            "field_name": data["field_name"], "previous_value": str(old_value) if old_value is not None else None,
            "new_value": str(data["corrected_value"]), "reason": reason, "corrected_by": identity.user_id,
            "created_at": now,
        })
        restated_acceptance_ids: list[str] = []
        existing_accs = t.read("strength_acceptances", {"customer_id": customer_id, "pour_id": current["pour_id"]})
        if existing_accs:
            acc = _run_acceptance(t, identity, t.get("pours", current["pour_id"]), resolved)
            restated_acceptance_ids.append(acc["acceptance_id"])
        # Restate striking assessments sourced from this test, if any.
        restated_assessments: list[str] = []
        approval_reopened = False
        for a in t.read("striking_assessments", {"customer_id": customer_id, "pour_id": current["pour_id"]}):
            if a.get("status") not in ("active", "reopened"):
                continue
            if a.get("strength_provenance_id") == test_id or (
                    a.get("strength_source") == "recorded_result" and
                    str(a.get("strength_at_striking_nmm2")) == str(current.get("average_strength_nmm2"))):
                from ..routes.temperatures import _restate_striking
                restated, reopened = _restate_striking(
                    t, customer_id, current_pour := t.get("pours", current["pour_id"]), a.get("strength_provenance_id"),
                    avg, resolved, identity.user_id)
                restated_assessments.extend(restated)
                approval_reopened = approval_reopened or reopened
        return {"correction_id": correction_id, "new_test_id": new_id, "previous_test_id": test_id,
                "new_average_strength_nmm2": num(avg, 2), "restated_acceptance_ids": restated_acceptance_ids,
                "restated_assessments": restated_assessments, "approval_reopened": bool(approval_reopened)}
    result = run_write(customer_id, f"cylinder.correction:{test_id}", data.get("idempotency_key"), _do)
    audit.log(identity, "cylinder.test_corrected", resource_type="cylinder_test", resource_id=test_id,
              project_id=pour["project_id"], category="cylinder",
              details={"field_name": data["field_name"], "new_test_id": result["new_test_id"],
                       "new_average_strength_nmm2": result["new_average_strength_nmm2"], "reason": reason})
    return result


@router.post("/api/pours/{pour_id}/strength-acceptance")
async def strength_acceptance(pour_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    data = await read_optional_json(request)
    pour = store().require_one("pours", pour_id, identity.customer_id, "pour")
    rbac.require_project_access(identity, pour["project_id"])
    if pour.get("status") == "closed":
        raise conflict("a closed pour takes no new work")
    resolved = limits.resolve_settings(identity.customer_id, pour["project_id"])

    def _do(t: Any) -> dict[str, Any]:
        current = t.get("pours", pour_id)
        if current.get("status") == "closed":
            raise conflict("a closed pour takes no new work")
        return _run_acceptance(t, identity, current, resolved)
    result = run_write(identity.customer_id, f"pour.strength_acceptance:{pour_id}", data.get("idempotency_key"), _do)
    audit.log(identity, "pour.strength_acceptance", resource_type="pour", resource_id=pour_id,
              project_id=pour["project_id"], category="cylinder",
              details={"acceptance_id": result["acceptance_id"], "status": result["status"],
                       "rolling_average": result["rolling_average"], "ncr_id": result.get("ncr_id")})
    if result.get("status") == "not accepted":
        notifications.role_holders_notice(identity.customer_id, pour["project_id"], "quality_manager", "ncr_escalation",
                                           "Strength not accepted", f"28-day strength for pour {pour.get('element_name')} was not accepted.")
        notifications.role_holders_notice(identity.customer_id, pour["project_id"], "supervising_engineer", "ncr_escalation",
                                           "Strength not accepted", f"28-day strength for pour {pour.get('element_name')} was not accepted.")
    return result
