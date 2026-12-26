"""Formulas 1 to 8 from document:3_FORMULAS_CONCRETE_POURS.md, with exact decimals and provenance.

Each formula compares exact figures with limits and rounds only for display. A missing input is
refused by name; an out-of-range input is refused with the reason; every default used is named.
"""
from __future__ import annotations

import json
import uuid
from decimal import Decimal
from typing import Any, Optional

from ..clock import now_iso
from ..errors import unprocessable
from .exact import PI, decimal, num, pct, q, shown
from .limits import provenance, value_of

GRADES: dict[str, Decimal] = {
    "C20/25": Decimal("20"), "C25/30": Decimal("25"), "C30/37": Decimal("30"), "C35/45": Decimal("35"),
    "C40/50": Decimal("40"), "C45/55": Decimal("45"), "C50/60": Decimal("50"), "C60/75": Decimal("60"),
}
GRADE_LIST = list(GRADES)

FORMULA_1 = "Rectangular: V1 = L x W x T; Cylinder: V1 = pi x (D / 2)^2 x H; Net volume = V1 x n; Order volume = Net volume x (1 + w / 100)"
FORMULA_2 = "Difference = net planned volume - volume poured; Difference, percent = difference / net planned volume x 100"
FORMULA_3 = "MI = sum of [max(0, Ti - T0) x dti]; te = MI / (Tref - T0) / 24; R = te / (a + b x te), never above 1; f = f28 x R"
FORMULA_4 = "Floor = 12 h, or 8 h only with the Engineer's special approval; H = largest of Floor, proposed time and project time; then strength check fc >= fs and fc >= fd"
FORMULA_5 = "A = (pi / 4) x d^2; f = P x 1000 / A"
FORMULA_6 = "One strength test = average of its cylinders; Check 1: average of every three tests in a row >= fck; Check 2: every single test >= fck - 3.5 when fck <= 35, else >= 0.90 x fck"
FORMULA_7 = "Difference = core temperature - surface temperature; Risk = yes when core > 70 or difference > 20"
FORMULA_8 = "t = a x R / (1 - b x R)"


def _js(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {k: _js(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_js(v) for v in value]
    return value


def _required_number(data: dict[str, Any], field: str, missing: list[str]) -> Optional[Decimal]:
    if data.get(field) is None or (isinstance(data.get(field), str) and not str(data[field]).strip()):
        missing.append(field)
        return None
    return decimal(data[field], field)


def record_formula_result(t: Any, *, customer_id: str, project_id: Optional[str], record_type: str,
                          record_id: str, formula_key: str, formula_text: str, inputs: Any, result: Any,
                          unit: str, display: Any, defaults_used: Any, overrides_used: Any, sources: Any,
                          compared: Any, is_acceptance_result: bool, label: str, created_by: str,
                          supersedes_result_id: Optional[str] = None) -> str:
    rid = "fr_" + uuid.uuid4().hex
    t.insert("formula_results", {
        "id": rid, "customer_id": customer_id, "project_id": project_id or "",
        "record_type": record_type, "record_id": record_id, "formula_key": formula_key,
        "formula_text": formula_text, "inputs_json": json.dumps(_js(inputs)),
        "result_json": json.dumps(_js(result)), "unit": unit, "display": json.dumps(_js(display)),
        "defaults_used_json": json.dumps(_js(defaults_used)), "overrides_used_json": json.dumps(_js(overrides_used)),
        "sources_json": json.dumps(_js(sources)), "compared_json": json.dumps(_js(compared)),
        "is_acceptance_result": bool(is_acceptance_result), "label": label,
        "supersedes_result_id": supersedes_result_id, "created_by": created_by, "created_at": now_iso(),
    })
    return rid


# ---------------- formula 1 ----------------
def formula_1(data: dict[str, Any], *, resolved: Optional[dict[str, dict[str, Any]]] = None) -> dict[str, Any]:
    shape = data.get("shape")
    if shape not in ("rectangular", "cylindrical"):
        raise unprocessable("shape must be one of: rectangular, cylindrical", "shape")
    needed = ["length_m", "width_m", "thickness_m"] if shape == "rectangular" else ["diameter_m", "height_m"]
    missing: list[str] = []
    dims: dict[str, Decimal] = {}
    for field in needed:
        dims[field] = _required_number(data, field, missing)
    if missing:
        raise unprocessable(f"missing required dimension{'s' if len(missing) > 1 else ''}: {', '.join(missing)}",
                            missing[0], missing_fields=missing)
    for field in needed:
        if dims[field] <= 0:
            raise unprocessable(f"{field} must be above zero", field)
    count_default = data.get("element_count") is None
    if count_default:
        n = Decimal(1)
    else:
        n_dec = decimal(data.get("element_count"), "element_count")
        if n_dec != n_dec.to_integral_value() or n_dec <= 0:
            raise unprocessable("element_count must be a whole number above zero", "element_count")
        n = n_dec
    waste_given = data.get("waste_percent") is not None and str(data.get("waste_percent")).strip() != ""
    waste: Optional[Decimal] = None
    if waste_given:
        waste = decimal(data.get("waste_percent"), "waste_percent")
        if waste < 0 or waste > 100:
            raise unprocessable("waste_percent must be from 0 to 100", "waste_percent")
        if Decimal("0") < waste < Decimal("1"):
            raise unprocessable("waste_percent is typed as 5 for 5 percent; a figure above 0 and below 1 is refused as a likely typing mistake", "waste_percent")
    if shape == "rectangular":
        v1 = dims["length_m"] * dims["width_m"] * dims["thickness_m"]
    else:
        v1 = PI * (dims["diameter_m"] / Decimal(2)) ** 2 * dims["height_m"]
    net = v1 * n
    order = net * (Decimal(1) + waste / Decimal(100)) if waste is not None else None
    defaults = []
    if count_default:
        defaults.append({"key": "element_count", "value": "1", "source": "default when not given (formula 1)"})
    inputs = {
        "shape": shape, **{k: str(v) for k, v in dims.items()}, "element_count": str(n),
        "waste_percent": str(waste) if waste is not None else None,
    }
    waste_note = "waste not given" if waste is None else f"waste {num(waste)}% given"
    return {
        "formula_key": "formula_1", "formula_text": FORMULA_1, "unit": "m3",
        "net_volume": net, "order_volume": order,
        "net_display": shown(net, 3), "order_display": shown(order, 3) if order is not None else None,
        "waste_note": waste_note, "inputs": inputs, "defaults_used": defaults, "overrides_used": [],
        "sources": [{"key": "formula_1", "source": "document:3_FORMULAS_CONCRETE_POURS.md, formula 1"}],
        "compared": {},
        "result": {"net_planned_volume_m3": str(net), "order_volume_m3": str(order) if order is not None else None,
                   "net_volume_display": shown(net, 3), "order_volume_display": shown(order, 3) if order is not None else None,
                   "waste_note": waste_note},
    }


# ---------------- formula 2 ----------------
def formula_2(planned: Any, poured: Any, *, resolved: dict[str, dict[str, Any]]) -> dict[str, Any]:
    planned_d = decimal(planned, "net_planned_volume_m3")
    poured_d = decimal(poured, "volume_poured_m3")
    if planned_d <= 0:
        raise unprocessable("net planned volume must be above zero", "net_planned_volume_m3")
    if poured_d < 0:
        raise unprocessable("volume_poured_m3 must not be negative", "volume_poured_m3")
    difference = planned_d - poured_d
    percent = difference / planned_d * Decimal(100)
    minor_threshold = value_of(resolved, "volume_minor_percent")
    major_threshold = value_of(resolved, "volume_major_percent")
    cutoff = min(minor_threshold, major_threshold)
    size = abs(percent)
    if size == 0:
        grade = "no deviation"
    elif size >= cutoff:
        grade = "major"
    else:
        grade = "minor"
    defaults, overrides = provenance(resolved, ["volume_minor_percent", "volume_major_percent"])
    return {
        "formula_key": "formula_2", "formula_text": FORMULA_2, "unit": "%", "difference": difference,
        "percent": percent, "deviation_grade": grade,
        "requires_inspection": grade == "major", "requires_reason": grade in ("minor", "major"),
        "thresholds": {"minor_percent": str(minor_threshold), "major_percent": str(major_threshold), "cutoff_percent": str(cutoff)},
        "inputs": {"net_planned_volume_m3": str(planned_d), "volume_poured_m3": str(poured_d)},
        "defaults_used": defaults, "overrides_used": overrides,
        "sources": [{"key": "formula_2", "source": "document:3_FORMULAS_CONCRETE_POURS.md, formula 2"},
                    {"key": "volume_grade", "source": "document:2_ENCODED_DATA_CONCRETE_POURS.md, Volume poured against planned"}],
        "compared": {"difference": str(difference), "abs_percent": str(size), "cutoff": str(cutoff)},
        "result": {"difference_m3": num(difference, 4), "difference_percent": num(percent, 3),
                   "deviation_grade": grade, "difference_display": shown(difference, 3),
                   "difference_percent_display": shown(percent, 1)},
    }


# ---------------- formula 3 ----------------
def formula_3(temperatures: list[Any], durations: list[Any], grade: str, *,
              resolved: dict[str, dict[str, Any]]) -> dict[str, Any]:
    if grade not in GRADES:
        raise unprocessable(f"grade must be one of: {', '.join(GRADE_LIST)}", "grade")
    if not isinstance(temperatures, list) or not isinstance(durations, list):
        raise unprocessable("temperatures and duration_hours must be lists", "temperatures_c")
    if not temperatures:
        raise unprocessable("no temperature readings were recorded; formula 3 cannot be worked out", "temperatures_c")
    if len(temperatures) != len(durations):
        raise unprocessable("temperatures_c and duration_hours must have the same length", "duration_hours")
    temps = [decimal(v, "temperatures_c") for v in temperatures]
    durs = [decimal(v, "duration_hours") for v in durations]
    for i, t in enumerate(temps):
        if t < Decimal("-30") or t > Decimal("100"):
            raise unprocessable(f"temperatures_c[{i}] must be from -30 to 100 degC", "temperatures_c")
    for i, d in enumerate(durs):
        if d <= 0:
            raise unprocessable(f"duration_hours[{i}] must be above zero", "duration_hours")
    t0 = value_of(resolved, "maturity_datum_c")
    tref = value_of(resolved, "maturity_reference_c")
    a = value_of(resolved, "maturity_a_days")
    b = value_of(resolved, "maturity_b")
    if tref - t0 <= 0:
        raise unprocessable("reference temperature must be above the datum temperature", "maturity_reference_c")
    mi = sum((max(Decimal(0), t - t0) * d for t, d in zip(temps, durs)), Decimal(0))
    te = mi / (tref - t0) / Decimal(24)
    denom = a + b * te
    if denom <= 0:
        raise unprocessable("strength-gain constants give a strength share that cannot be worked out", "maturity_a_days")
    r = te / denom
    if r > 1:
        r = Decimal(1)
    f28 = GRADES[grade]
    f = f28 * r
    defaults, overrides = provenance(resolved, ["maturity_datum_c", "maturity_reference_c", "maturity_a_days", "maturity_b"])
    inputs = {"temperatures_c": [str(t) for t in temps], "duration_hours": [str(d) for d in durs],
              "grade": grade, "datum_c": str(t0), "reference_c": str(tref), "a_days": str(a), "b": str(b),
              "cylinder_strength_nmm2": str(f28)}
    return {
        "formula_key": "formula_3", "formula_text": FORMULA_3, "unit": "N/mm2",
        "maturity_index": mi, "equivalent_age_days": te, "strength_share": r, "early_strength": f,
        "display": {"maturity_index": num(mi, 3), "equivalent_age_days": shown(te, 3),
                    "strength_share": pct(r, 1), "early_strength_nmm2": shown(f, 1)},
        "inputs": inputs, "defaults_used": defaults, "overrides_used": overrides,
        "sources": [{"key": "formula_3", "source": "document:3_FORMULAS_CONCRETE_POURS.md, formula 3"},
                    {"key": "grade", "source": "document:2_ENCODED_DATA_CONCRETE_POURS.md, Concrete grades"}],
        "compared": {},
        "result": {"maturity_index": num(mi, 3), "equivalent_age_days": num(te, 3),
                   "strength_share": num(r, 6), "early_strength_nmm2": num(f, 1),
                   "early_strength_exact": str(f), "strength_share_exact": str(r),
                   "maturity_index_exact": str(mi), "equivalent_age_days_exact": str(te),
                   "display_strength_share": pct(r, 1), "is_acceptance_result": False,
                   "label": "Formwork support only; not an acceptance result"},
    }


# ---------------- formula 4 ----------------
def formula_4(*, proposed_hours: Any, project_min_hours: Any, floor_hours: Decimal,
              strength_source: str, strength_at_striking: Any, designer_required: Any,
              special_approval_used: bool, resolved: dict[str, dict[str, Any]], strength_provenance_id: Optional[str]) -> dict[str, Any]:
    proposed = decimal(proposed_hours, "proposed_hours")
    if proposed < 0:
        raise unprocessable("proposed_hours must not be negative", "proposed_hours")
    proj_min: Optional[Decimal] = None
    if project_min_hours not in (None, ""):
        proj_min = decimal(project_min_hours, "project_min_hours")
        if proj_min <= 0:
            raise unprocessable("project_min_hours must be above zero", "project_min_hours")
    h = max(floor_hours, proposed, proj_min if proj_min is not None else Decimal(0))
    fs = value_of(resolved, "striking_surface_min_nmm2")
    fc: Optional[Decimal] = None
    if strength_at_striking not in (None, ""):
        fc = decimal(strength_at_striking, "strength_at_striking_nmm2")
    fd: Optional[Decimal] = None
    if designer_required not in (None, ""):
        fd = decimal(designer_required, "designer_required_nmm2")
    failed: list[str] = []
    if fc is None or fd is None:
        strength_met = False
        failed.append("strength_not_proven")
    else:
        if fc < fs:
            failed.append("surface_strength")
        if fc < fd:
            failed.append("designer_required")
        strength_met = not failed
    parts = []
    if proposed < h:
        parts.append(f"Proposed time raised to {num(h)} hours.")
    if strength_met:
        answer = f"Formwork may be struck at {num(h)} hours; strength met."
    elif fc is None or fd is None:
        answer = f"{num(h)} hours is a time only; strength not proven."
    else:
        why = []
        if "surface_strength" in failed:
            why.append(f"surface strength {num(fc, 2)} below {num(fs, 2)} N/mm2")
        if "designer_required" in failed:
            why.append(f"strength {num(fc, 2)} below the designer's {num(fd, 2)} N/mm2")
        answer = f"Formwork stays, for at least {num(h)} hours and until a new result passes; failed checks: {'; '.join(why)}."
    if parts:
        answer = " ".join(parts) + " " + answer
    if special_approval_used:
        answer = f"Special approval with reference used (floor {num(floor_hours)} hours). " + answer
    defaults, overrides = provenance(resolved, ["striking_floor_hours", "striking_floor_special_hours", "striking_surface_min_nmm2"])
    inputs = {"proposed_hours": str(proposed), "project_min_hours": str(proj_min) if proj_min is not None else None,
              "floor_hours": str(floor_hours), "strength_source": strength_source,
              "strength_at_striking_nmm2": str(fc) if fc is not None else None,
              "designer_required_nmm2": str(fd) if fd is not None else None,
              "special_approval_used": special_approval_used, "strength_provenance_id": strength_provenance_id}
    return {
        "formula_key": "formula_4", "formula_text": FORMULA_4, "unit": "hours",
        "h_hours": h, "floor_hours": floor_hours, "strength_met": strength_met,
        "failed_checks": failed, "answer": answer, "strength_source": strength_source,
        "strength_provenance_id": strength_provenance_id, "special_approval_used": special_approval_used,
        "inputs": inputs, "defaults_used": defaults, "overrides_used": overrides,
        "sources": [{"key": "formula_4", "source": "document:3_FORMULAS_CONCRETE_POURS.md, formula 4"}],
        "compared": {"fc": str(fc) if fc is not None else None, "fs": str(fs), "fd": str(fd) if fd is not None else None},
        "result": {"H_hours": num(h, 3), "floor_hours": num(floor_hours, 3), "strength_met": strength_met,
                   "failed_checks": failed, "answer": answer},
    }


# ---------------- formula 5 ----------------
def formula_5(failure_load_kn: Any, diameter_mm: Any = None) -> dict[str, Any]:
    load = decimal(failure_load_kn, "failure_load_kn")
    if load <= 0:
        raise unprocessable("failure_load_kn must be above zero", "failure_load_kn")
    default_used = diameter_mm in (None, "")
    d = Decimal("150") if default_used else decimal(diameter_mm, "diameter_mm")
    if d < 100 or d > 300:
        raise unprocessable("diameter_mm must be from 100 to 300 mm for a cylinder", "diameter_mm")
    area = PI / Decimal(4) * d * d
    strength = load * Decimal(1000) / area
    defaults = [{"key": "diameter_mm", "value": "150", "source": "ASTM C39 standard cylinder (formula 5)"}] if default_used else []
    return {
        "formula_key": "formula_5", "formula_text": FORMULA_5, "unit": "N/mm2",
        "strength": strength, "area_mm2": area, "diameter_mm": d, "failure_load_kn": load,
        "diameter_default_used": default_used,
        "inputs": {"failure_load_kn": str(load), "diameter_mm": str(d)},
        "defaults_used": defaults, "overrides_used": [],
        "sources": [{"key": "formula_5", "source": "document:3_FORMULAS_CONCRETE_POURS.md, formula 5"}],
        "compared": {},
        "result": {"strength_nmm2": num(strength, 2), "area_mm2": num(area, 2)},
    }


# ---------------- formula 6 ----------------
def formula_6(tests: list[dict[str, Any]], grade: str, *, resolved: dict[str, dict[str, Any]]) -> dict[str, Any]:
    if grade not in GRADES:
        raise unprocessable(f"grade must be one of: {', '.join(GRADE_LIST)}", "grade")
    fck = GRADES[grade]
    ordered = sorted(tests, key=lambda x: (str(x.get("sampling_date") or ""), str(x.get("created_at") or ""), str(x.get("id") or "")))
    values = [(t["id"], decimal(t["average_exact"] if t.get("average_exact") not in (None, "") else t["average_strength_nmm2"], "average_strength_nmm2"))
              for t in ordered]
    delta = value_of(resolved, "acceptance_single_delta")
    ratio = value_of(resolved, "acceptance_single_ratio")
    min_single = fck - delta if fck <= Decimal("35") else fck * ratio
    failing = [tid for tid, val in values if val < min_single]
    check2 = not failing
    windows: list[tuple[list[str], Decimal]] = []
    if len(values) >= 3:
        for i in range(0, len(values) - 2):
            chunk = values[i:i + 3]
            avg = sum((v for _, v in chunk), Decimal(0)) / Decimal(3)
            windows.append(([tid for tid, _ in chunk], avg))
    check1 = bool(windows) and all(avg >= fck for _, avg in windows)
    if len(values) == 0:
        rolling = None
    elif len(values) >= 3:
        rolling = windows[-1][1]
    else:
        rolling = sum((v for _, v in values), Decimal(0)) / Decimal(len(values))
    if not check2:
        status = "not accepted"
    elif len(values) < 3:
        status = "not enough tests yet"
    elif not check1:
        status = "not accepted"
    else:
        status = "accepted"
    defaults, overrides = provenance(resolved, ["acceptance_single_delta", "acceptance_single_ratio", "acceptance_age_days"])
    return {
        "formula_key": "formula_6", "formula_text": FORMULA_6, "unit": "N/mm2",
        "status": status, "rolling_average": rolling, "check1_pass": check1, "check2_pass": check2,
        "failing_test_ids": failing, "min_single_allowed": min_single, "tests_count": len(values),
        "fck": fck, "ordered_tests": [tid for tid, _ in values],
        "inputs": {"grade": grade, "tests": [{"id": tid, "average_strength_nmm2": str(val),
                                              "sampling_date": t.get("sampling_date")} for (tid, val), t in zip(values, ordered)]},
        "defaults_used": defaults, "overrides_used": overrides,
        "sources": [{"key": "formula_6", "source": "document:3_FORMULAS_CONCRETE_POURS.md, formula 6"},
                    {"key": "acceptance", "source": "document:2_ENCODED_DATA_CONCRETE_POURS.md, Cylinder tests and acceptance"}],
        "compared": {"fck": str(fck), "min_single_allowed": str(min_single), "delta": str(delta), "ratio": str(ratio)},
        "result": {"status": status, "rolling_average": num(rolling, 2) if rolling is not None else None,
                   "check1_pass": check1, "check2_pass": check2, "failing_test_ids": failing,
                   "min_single_allowed": num(min_single, 2), "tests_count": len(values)},
    }


# ---------------- formula 7 ----------------
def formula_7(core: Any, surface: Any, *, resolved: dict[str, dict[str, Any]]) -> dict[str, Any]:
    core_d = decimal(core, "core_temperature_c")
    surf_d = decimal(surface, "surface_temperature_c")
    if core_d < Decimal("-30") or core_d > Decimal("100"):
        raise unprocessable("core_temperature_c must be from -30 to 100 degC", "core_temperature_c")
    if surf_d < Decimal("-30") or surf_d > Decimal("100"):
        raise unprocessable("surface_temperature_c must be from -30 to 100 degC", "surface_temperature_c")
    difference = core_d - surf_d
    core_limit = value_of(resolved, "mass_core_limit_c")
    diff_limit = value_of(resolved, "mass_diff_limit_c")
    core_exceeded = core_d > core_limit
    diff_exceeded = difference > diff_limit
    risk = core_exceeded or diff_exceeded
    reasons = []
    if core_exceeded:
        reasons.append(f"core {num(core_d, 2)} degC is above the {num(core_limit, 2)} degC limit")
    if diff_exceeded:
        reasons.append(f"core-to-surface difference {num(difference, 2)} degC is above the {num(diff_limit, 2)} degC limit")
    defaults, overrides = provenance(resolved, ["mass_core_limit_c", "mass_diff_limit_c"])
    return {
        "formula_key": "formula_7", "formula_text": FORMULA_7, "unit": "degC",
        "difference": difference, "risk": risk, "core_exceeded": core_exceeded, "diff_exceeded": diff_exceeded,
        "reasons": reasons,
        "inputs": {"core_temperature_c": str(core_d), "surface_temperature_c": str(surf_d)},
        "defaults_used": defaults, "overrides_used": overrides,
        "sources": [{"key": "formula_7", "source": "document:3_FORMULAS_CONCRETE_POURS.md, formula 7"},
                    {"key": "mass_limits", "source": "document:2_ENCODED_DATA_CONCRETE_POURS.md, Mass concrete limits (site experience, no standard named)"}],
        "compared": {"core": str(core_d), "diff": str(difference), "core_limit": str(core_limit), "diff_limit": str(diff_limit)},
        "result": {"difference_c": num(difference, 3), "risk": risk, "core_exceeded": core_exceeded,
                   "diff_exceeded": diff_exceeded, "reasons": reasons},
    }


# ---------------- formula 8 ----------------
def formula_8(target_share: Any, a: Decimal, b: Decimal, *, overrides_used: Optional[list[dict[str, Any]]] = None) -> dict[str, Any]:
    r = decimal(target_share, "target_share")
    if r <= 0 or r > 1:
        raise unprocessable("target_share must be above 0 and not above 1", "target_share")
    denom = Decimal(1) - b * r
    if denom <= 0:
        raise unprocessable("that share is never reached: 1 - b x R is 0 or less", "target_share")
    days = a * r / denom
    return {
        "formula_key": "formula_8", "formula_text": FORMULA_8, "unit": "days",
        "days": days, "share": r, "constants_used": {"a_days": str(a), "b": str(b)},
        "inputs": {"target_share": str(r), "a_days": str(a), "b": str(b)},
        "overrides_used": overrides_used or [],
        "sources": [{"key": "formula_8", "source": "document:3_FORMULAS_CONCRETE_POURS.md, formula 8"}],
        "compared": {"denominator": str(denom)},
        "result": {"days": num(days, 2), "share": num(r, 4),
                   "constants_used": {"a_days": str(a), "b": str(b)}},
    }
