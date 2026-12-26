"""Formulas 1 to 8: worked examples, exact limits, refusals, defaults, overrides and provenance.

Each check is written from document 3 (the formula file), document 2 (the encoded limits) and the
capability words, not from the product's implementation.
"""
from __future__ import annotations

import uuid
from decimal import Decimal

import pytest

from app.calculations import formulas, limits
from app.calculations.exact import num, shown


def _default_resolved() -> dict:
    """The built-in figures exactly as document 2 states them (no customer or DB involved)."""
    out = {}
    for key, spec in limits.DEFAULTS.items():
        out[key] = {
            "value": spec["value"], "source": spec["source"], "version": 0, "effective_from": "1900-01-01",
            "from": "builtin", "changed_by": None, "key": key,
        }
    return out


# ---------------------------------------------------------------------------
# Direct worked examples from document 3
# ---------------------------------------------------------------------------

def test_formula_1_worked_examples_missing_dimension_and_waste_typing_mistake():
    resolved = _default_resolved()
    wall = formulas.formula_1({"shape": "rectangular", "length_m": 12, "width_m": 0.4, "thickness_m": 3.5,
                               "element_count": 1, "waste_percent": 5}, resolved=resolved)
    assert shown(wall["net_volume"], 3) == "16.800"
    assert shown(wall["order_volume"], 3) == "17.640"
    assert wall["defaults_used"] == []

    column = formulas.formula_1({"shape": "cylindrical", "diameter_m": 0.6, "height_m": 4, "element_count": 6},
                                resolved=resolved)
    assert shown(column["net_volume"], 3) == "6.786"
    assert column["order_volume"] is None
    assert "waste not given" in column["waste_note"]

    # number of elements is 1 when not given, and the default is named
    one = formulas.formula_1({"shape": "rectangular", "length_m": 2, "width_m": 1, "thickness_m": 0.5}, resolved=resolved)
    assert shown(one["net_volume"], 3) == "1.000"
    assert any(d["key"] == "element_count" for d in one["defaults_used"])

    # missing dimension asked for by name, never taken as zero
    with pytest.raises(Exception) as missing:
        formulas.formula_1({"shape": "rectangular", "length_m": 2, "thickness_m": 0.5}, resolved=resolved)
    assert getattr(missing.value, "field", None) == "width_m"

    # waste above 0 and below 1 is refused as a likely typing mistake
    with pytest.raises(Exception) as waste:
        formulas.formula_1({"shape": "rectangular", "length_m": 2, "width_m": 1, "thickness_m": 0.5,
                            "waste_percent": 0.5}, resolved=resolved)
    assert getattr(waste.value, "field", None) == "waste_percent"
    assert "typing" in str(waste.value).lower()

    # dimensions must be above zero
    with pytest.raises(Exception) as zero:
        formulas.formula_1({"shape": "rectangular", "length_m": 2, "width_m": 0, "thickness_m": 0.5}, resolved=resolved)
    assert getattr(zero.value, "field", None) == "width_m"


def test_formula_2_worked_examples_grades_and_negative_difference():
    resolved = _default_resolved()
    minor = formulas.formula_2(16.8, 16.2, resolved=resolved)
    assert num(minor["difference"], 3) == 0.6
    assert num(minor["percent"], 1) == 3.6
    assert minor["deviation_grade"] == "minor"
    assert minor["requires_reason"] is True and minor["requires_inspection"] is False

    major = formulas.formula_2(16.8, 15.0, resolved=resolved)
    assert num(major["difference"], 3) == 1.8
    assert num(major["percent"], 1) == 10.7
    assert major["deviation_grade"] == "major"
    assert major["requires_inspection"] is True

    none_grade = formulas.formula_2(16.8, 16.8, resolved=resolved)
    assert none_grade["deviation_grade"] == "no deviation"
    assert none_grade["requires_reason"] is False

    # a negative figure means more was poured than planned
    over = formulas.formula_2(16.8, 18.0, resolved=resolved)
    assert over["difference"] < 0 and over["percent"] < 0
    assert over["deviation_grade"] == "minor"

    # exact boundary: 10% is major, below 10% is minor
    boundary = formulas.formula_2(Decimal("10"), Decimal("9"), resolved=resolved)
    assert boundary["deviation_grade"] == "major"
    almost = formulas.formula_2(Decimal("10"), Decimal("9.01"), resolved=resolved)
    assert almost["deviation_grade"] == "minor"


def test_formula_3_worked_examples_below_datum_exact_limits_and_refusals():
    resolved = _default_resolved()
    first = formulas.formula_3([28, 34, 31], [12, 12, 12], "C30/37", resolved=resolved)
    assert num(first["maturity_index"], 3) == 1476
    assert num(first["equivalent_age_days"], 3) == 2.05
    assert num(first["strength_share"], 4) == 0.356987 or round(num(first["strength_share"], 3), 3) == 0.357
    assert num(first["early_strength"], 1) == 10.7
    assert {d["key"] for d in first["defaults_used"]} >= {"maturity_datum_c", "maturity_reference_c",
                                                           "maturity_a_days", "maturity_b"}
    assert any("Nurse-Saul" in d["source"] for d in first["defaults_used"])
    assert first["unit"] == "N/mm2"

    second = formulas.formula_3([18], [12], "C30/37", resolved=resolved)
    assert num(second["maturity_index"], 3) == 336
    assert num(second["equivalent_age_days"], 3) == 0.467
    assert num(second["early_strength"], 1) == 3.2

    third = formulas.formula_3([25, 30, 28], [12, 12, 12], "C40/50", resolved=resolved)
    assert num(third["maturity_index"], 3) == 1356
    assert num(third["equivalent_age_days"], 3) == 1.883
    assert num(third["early_strength"], 1) == 13.5

    # a temperature below the datum adds nothing; it is not counted as negative
    below = formulas.formula_3([-15, 20], [12, 12], "C30/37", resolved=resolved)
    assert num(below["maturity_index"], 3) == 360  # 0 + (20 - -10) * 12

    # share is never above 1
    capped = formulas.formula_3([60], [100000], "C30/37", resolved=resolved)
    assert capped["strength_share"] == Decimal("1")
    assert num(capped["early_strength"], 1) == 30.0

    # accepted temperatures are -30 to 100
    assert formulas.formula_3([-30], [12], "C30/37", resolved=resolved)["strength_share"] <= Decimal("0")
    with pytest.raises(Exception) as hot:
        formulas.formula_3([101], [12], "C30/37", resolved=resolved)
    assert getattr(hot.value, "field", None) == "temperatures_c"
    with pytest.raises(Exception) as cold:
        formulas.formula_3([-31], [12], "C30/37", resolved=resolved)
    assert getattr(cold.value, "field", None) == "temperatures_c"

    # lists of different length and durations above zero
    with pytest.raises(Exception) as lengths:
        formulas.formula_3([28, 34], [12], "C30/37", resolved=resolved)
    assert getattr(lengths.value, "field", None) == "duration_hours"
    with pytest.raises(Exception) as zero_duration:
        formulas.formula_3([28], [0], "C30/37", resolved=resolved)
    assert getattr(zero_duration.value, "field", None) == "duration_hours"
    with pytest.raises(Exception) as no_temps:
        formulas.formula_3([], [], "C30/37", resolved=resolved)
    assert getattr(no_temps.value, "field", None) == "temperatures_c"


def test_formula_4_worked_examples_floor_strength_and_failed_checks():
    resolved = _default_resolved()

    def run(**kw):
        defaults = dict(proposed_hours=36, project_min_hours=None, floor_hours=Decimal("12"),
                        strength_source="recorded_result", strength_at_striking=Decimal("10.7"),
                        designer_required=Decimal("5"), special_approval_used=False, resolved=resolved,
                        strength_provenance_id=None)
        defaults.update(kw)
        return formulas.formula_4(**defaults)

    a = run(proposed_hours=36)
    assert num(a["h_hours"], 3) == 36 and a["strength_met"] is True

    b = run(proposed_hours=10)
    assert num(b["h_hours"], 3) == 12 and b["strength_met"] is True
    assert "raised to 12" in b["answer"]

    c = run(proposed_hours=12, strength_at_striking=Decimal("3.2"), designer_required=Decimal("5"))
    assert num(c["h_hours"], 3) == 12 and c["strength_met"] is False
    assert "designer_required" in c["failed_checks"]
    assert "Formwork stays" in c["answer"] and "5" in c["answer"]

    d = run(proposed_hours=8, floor_hours=Decimal("8"), strength_at_striking=Decimal("7"),
            special_approval_used=True)
    assert num(d["h_hours"], 3) == 8 and d["strength_met"] is True

    e = run(proposed_hours=6, floor_hours=Decimal("8"), strength_at_striking=Decimal("7"),
            special_approval_used=True)
    assert num(e["h_hours"], 3) == 8 and e["strength_met"] is True

    f = run(proposed_hours=12, project_min_hours=24, strength_at_striking=Decimal("7"))
    assert num(f["h_hours"], 3) == 24 and f["strength_met"] is True

    g = run(proposed_hours=8, strength_source="none", strength_at_striking=None,
            designer_required=Decimal("5"))
    assert num(g["h_hours"], 3) == 12
    assert g["strength_met"] is False and "strength_not_proven" in g["failed_checks"]
    assert "strength not proven" in g["answer"].lower()

    # a high strength never lowers H
    high = run(proposed_hours=36, strength_at_striking=Decimal("99"), designer_required=Decimal("5"))
    assert num(high["h_hours"], 3) == 36
    # surface minimum below 3.0 fails the surface check
    low = run(proposed_hours=24, strength_at_striking=Decimal("2.5"), designer_required=Decimal("2"))
    assert low["strength_met"] is False and "surface_strength" in low["failed_checks"]


def test_formula_5_worked_examples_default_diameter_and_refusals():
    a = formulas.formula_5(560, 150)
    b = formulas.formula_5(548, 150)
    c = formulas.formula_5(250, 100)
    assert num(a["strength"], 2) == 31.69
    assert num(b["strength"], 2) == 31.01
    assert num(c["strength"], 2) == 31.83

    defaulted = formulas.formula_5(560, None)
    assert defaulted["diameter_default_used"] is True
    assert any(d["key"] == "diameter_mm" and d["value"] == "150" for d in defaulted["defaults_used"])
    assert num(defaulted["strength"], 2) == 31.69

    for bad in (99, 301):
        with pytest.raises(Exception) as refused:
            formulas.formula_5(500, bad)
        assert getattr(refused.value, "field", None) == "diameter_mm"
    with pytest.raises(Exception) as load:
        formulas.formula_5(0, 150)
    assert getattr(load.value, "field", None) == "failure_load_kn"


def _test(tid: str, average: str, sampling_date: str) -> dict:
    return {"id": tid, "average_exact": average, "sampling_date": sampling_date, "created_at": sampling_date}


def test_formula_6_worked_examples_both_checks_min_single_and_order():
    resolved = _default_resolved()
    accepted = formulas.formula_6(
        [_test("a", "31.4", "2024-01-01"), _test("b", "27.9", "2024-01-02"), _test("c", "32.6", "2024-01-03")],
        "C30/37", resolved=resolved)
    assert accepted["status"] == "accepted"
    assert num(accepted["rolling_average"], 2) == 30.63
    assert num(accepted["min_single_allowed"], 2) == 26.5

    single_fail = formulas.formula_6(
        [_test("a", "31.4", "2024-01-01"), _test("b", "26.2", "2024-01-02"), _test("c", "33.0", "2024-01-03")],
        "C30/37", resolved=resolved)
    assert single_fail["status"] == "not accepted"
    assert single_fail["check1_pass"] is True and single_fail["check2_pass"] is False
    assert single_fail["failing_test_ids"] == ["b"]
    assert num(single_fail["rolling_average"], 2) == 30.2

    average_fail = formulas.formula_6(
        [_test("a", "30.5", "2024-01-01"), _test("b", "29.0", "2024-01-02"), _test("c", "29.6", "2024-01-03")],
        "C30/37", resolved=resolved)
    assert average_fail["status"] == "not accepted"
    assert average_fail["check1_pass"] is False and average_fail["check2_pass"] is True
    assert num(average_fail["rolling_average"], 2) == 29.7

    high = formulas.formula_6(
        [_test("a", "46.0", "2024-01-01"), _test("b", "37.5", "2024-01-02"), _test("c", "39.0", "2024-01-03")],
        "C40/50", resolved=resolved)
    assert high["status"] == "accepted"
    assert num(high["rolling_average"], 2) == 40.83
    assert num(high["min_single_allowed"], 2) == 36.0

    # exactly on the single-test limit passes (26.5 for C30/37)
    on_limit = formulas.formula_6(
        [_test("a", "31.4", "2024-01-01"), _test("b", "26.5", "2024-01-02"), _test("c", "33.0", "2024-01-03")],
        "C30/37", resolved=resolved)
    assert on_limit["check2_pass"] is True

    # fewer than three tests: check 2 runs; not accepted if a single fails, else not enough tests yet
    one_pass = formulas.formula_6([_test("a", "31.0", "2024-01-01")], "C30/37", resolved=resolved)
    assert one_pass["status"] == "not enough tests yet"
    one_fail = formulas.formula_6([_test("a", "26.4", "2024-01-01")], "C30/37", resolved=resolved)
    assert one_fail["status"] == "not accepted"

    # tests are taken in sampling-date order regardless of insertion order
    unordered = formulas.formula_6(
        [_test("c", "32.6", "2024-01-03"), _test("a", "31.4", "2024-01-05"), _test("b", "27.9", "2024-01-01")],
        "C30/37", resolved=resolved)
    assert unordered["ordered_tests"] == ["b", "c", "a"]


def test_formula_7_worked_examples_exact_limit_and_core_limit():
    resolved = _default_resolved()
    no_risk = formulas.formula_7(66, 48, resolved=resolved)
    assert no_risk["difference"] == Decimal("18") and no_risk["risk"] is False

    risk = formulas.formula_7(68, 45, resolved=resolved)
    assert risk["difference"] == Decimal("23") and risk["risk"] is True
    assert risk["diff_exceeded"] is True and risk["core_exceeded"] is False

    # 45.7 - 25.7 is exactly 20.0, exactly on the limit, no risk
    exact = formulas.formula_7(45.7, 25.7, resolved=resolved)
    assert exact["difference"] == Decimal("20.0")
    assert exact["risk"] is False and exact["diff_exceeded"] is False

    # 20.001 is over the limit
    over = formulas.formula_7(45.701, 25.7, resolved=resolved)
    assert over["difference"] > Decimal("20") and over["risk"] is True

    core_hot = formulas.formula_7(70.001, 60, resolved=resolved)
    assert core_hot["core_exceeded"] is True and core_hot["risk"] is True
    core_limit_exact = formulas.formula_7(70, 60, resolved=resolved)
    assert core_limit_exact["risk"] is False


def test_formula_8_worked_example_refusals_and_never_reached():
    resolved = _default_resolved()
    a, b = resolved["maturity_a_days"]["value"], resolved["maturity_b"]["value"]
    calc = formulas.formula_8(0.70, a, b)
    assert num(calc["days"], 2) == 6.91
    assert num(calc["share"], 4) == 0.7
    for bad in (0, -0.1, 1.01):
        with pytest.raises(Exception) as refused:
            formulas.formula_8(bad, a, b)
        assert getattr(refused.value, "field", None) == "target_share"
    # 1 - b x R is 0 or less: that share is never reached
    with pytest.raises(Exception) as never:
        formulas.formula_8(1, Decimal("4"), Decimal("1"))
    assert "never reached" in str(never.value).lower()


# ---------------------------------------------------------------------------
# API-level formula routes and provenance
# ---------------------------------------------------------------------------

def test_pour_planning_api_examples_missing_dimensions_waste_and_refusals(world):
    p1 = world.project_id
    wall = world.ok(world.post("/api/pours", who="admin", json=world.pour_payload(p1)))
    assert wall["net_planned_volume_m3"] == 16.8
    assert wall["order_volume_m3"] == 17.64
    assert wall["net_volume_display"] == "16.800"
    assert "5%" in wall["waste_note"]
    assert wall["missing_fields"] == []

    read = world.ok(world.get(f"/api/pours/{wall['pour_id']}", who="admin"))
    f1 = [r for r in read["formula_results"] if r["formula_key"] == "formula_1"]
    assert f1 and f1[0]["unit"] == "m3"
    assert f1[0]["inputs"]["length_m"] == "12"
    assert any("document:3_FORMULAS_CONCRETE_POURS.md" in s.get("source", "") for s in f1[0]["sources"])

    # column 0.6 m diameter, 4 m high, six elements, no waste given: net 6.786 m3
    column = world.ok(world.post("/api/pours", who="admin", json=world.pour_payload(
        p1, shape="cylindrical", diameter_m=0.6, height_m=4, element_count=6, waste_percent=None,
        length_m=None, width_m=None, thickness_m=None)))
    assert column["net_planned_volume_m3"] == 6.786
    assert column["order_volume_m3"] is None
    assert "waste not given" in column["waste_note"].lower()

    before = world.ok(world.get("/api/pours", who="admin"))["count"]
    # a missing dimension is asked for by name and nothing is stored
    missing = world.post("/api/pours", who="admin", json={
        "project_id": p1, "element_name": "Beam", "location": "L2", "drawing_ref": "S-2", "spec_ref": "Spec",
        "concrete_grade": "C30/37", "shape": "rectangular", "length_m": 5, "thickness_m": 0.5,
    })
    assert missing.status_code == 422
    assert missing.json()["field"] == "width_m"
    assert "width_m" in missing.json()["detail"]

    # a dimension at zero is refused by name, never taken as zero silently
    zero = world.post("/api/pours", who="admin", json=world.pour_payload(p1, width_m=0))
    assert zero.status_code == 422 and zero.json()["field"] == "width_m"

    # waste typed above 0 and below 1 is a likely typing mistake
    waste = world.post("/api/pours", who="admin", json=world.pour_payload(p1, waste_percent=0.5))
    assert waste.status_code == 422 and waste.json()["field"] == "waste_percent"
    assert "typing" in waste.json()["detail"].lower()

    # number of elements defaults to 1 and the default is named in the stored result
    defaulted = world.ok(world.post("/api/pours", who="admin", json={
        **{k: v for k, v in world.pour_payload(p1).items() if k != "element_count"},
        "length_m": 2, "width_m": 1, "thickness_m": 0.5, "waste_percent": None,
    }))
    assert defaulted["net_planned_volume_m3"] == 1.0
    got = world.ok(world.get(f"/api/pours/{defaulted['pour_id']}", who="admin"))
    f1d = [r for r in got["formula_results"] if r["formula_key"] == "formula_1"][0]
    assert any(d["key"] == "element_count" for d in f1d["defaults_used"])

    # fixed set refusals and missing required fields never store a partial record
    bad_grade = world.post("/api/pours", who="admin", json=world.pour_payload(p1, concrete_grade="C99/99"))
    assert bad_grade.status_code == 422 and bad_grade.json()["field"] == "concrete_grade"
    bad_shape = world.post("/api/pours", who="admin", json=world.pour_payload(p1, shape="hexagonal"))
    assert bad_shape.status_code == 422 and bad_shape.json()["field"] == "shape"
    no_location = world.post("/api/pours", who="admin", json={k: v for k, v in world.pour_payload(p1).items()
                                                             if k != "location"})
    assert no_location.status_code == 422 and no_location.json()["field"] == "location"
    after = world.ok(world.get("/api/pours", who="admin"))["count"]
    assert after == before + 1  # only the defaulted pour was stored after the first four pours


def _started(world, project_id=None, **kw):
    return world.started_pour(project_id or world.project_id, who="admin", **kw)


def test_pour_volume_reconciliation_api_minor_major_ncr_and_refusals(world):
    p1 = world.project_id
    # minor: planned 16.8, poured 16.2 -> 0.6 m3, 3.6%, minor, reason asked for
    run_minor = _started(world, p1)
    finish_minor = world.ok(world.post(f"/api/pours/{run_minor['pour_id']}/finish", who="admin",
                                       json={"finished_at": world.now_iso(), "volume_poured_m3": 16.2,
                                             "deviation_reason": "small loss at pump"}))
    assert finish_minor["difference_m3"] == 0.6
    assert round(finish_minor["difference_percent"], 1) == 3.6
    assert finish_minor["deviation_grade"] == "minor"
    assert finish_minor["requires_reason"] is True and finish_minor["requires_inspection"] is False
    assert finish_minor["ncr_id"] is None
    read_minor = world.ok(world.get(f"/api/pours/{run_minor['pour_id']}", who="admin"))
    assert read_minor["deviation_grade"] == "minor" and read_minor["difference_m3"] == 0.6
    assert any(r["formula_key"] == "formula_2" for r in read_minor["formula_results"])

    # major: planned 16.8, poured 15.0 -> 1.8 m3, 10.7%, a non-conformance is recorded and inspection required
    run_major = _started(world, p1)
    finish_major = world.ok(world.post(f"/api/pours/{run_major['pour_id']}/finish", who="admin",
                                       json={"finished_at": world.now_iso(), "volume_poured_m3": 15.0}))
    assert finish_major["difference_m3"] == 1.8
    assert round(finish_major["difference_percent"], 1) == 10.7
    assert finish_major["deviation_grade"] == "major"
    assert finish_major["requires_inspection"] is True
    assert finish_major["ncr_id"]
    ncr = world.ok(world.get(f"/api/nonconformances/{finish_major['ncr_id']}", who="admin"))
    assert ncr["pour_id"] == run_major["pour_id"]
    assert ncr["status"] == "RAISED"
    read_major = world.ok(world.get(f"/api/pours/{run_major['pour_id']}", who="admin"))
    assert read_major["ncr_id"] == finish_major["ncr_id"]
    assert read_major["deviation_grade"] == "major"

    # no deviation exactly on plan
    run_none = _started(world, p1)
    finish_none = world.ok(world.post(f"/api/pours/{run_none['pour_id']}/finish", who="admin",
                                      json={"finished_at": world.now_iso(), "volume_poured_m3": 16.8}))
    assert finish_none["difference_m3"] == 0
    assert finish_none["deviation_grade"] == "no deviation"
    assert finish_none["requires_reason"] is False

    # more was poured than planned: negative difference and percent
    run_over = _started(world, p1)
    finish_over = world.ok(world.post(f"/api/pours/{run_over['pour_id']}/finish", who="admin",
                                      json={"finished_at": world.now_iso(), "volume_poured_m3": 18.0,
                                            "deviation_reason": "over-order"}))
    assert finish_over["difference_m3"] < 0 and finish_over["difference_percent"] < 0
    assert finish_over["deviation_grade"] == "minor"

    # refused while the pour is not finished (not started)
    unstarted = world.plan_pour(p1, who="admin")
    refused = world.post(f"/api/pours/{unstarted['pour_id']}/finish", who="admin",
                         json={"finished_at": world.now_iso(), "volume_poured_m3": 16.8})
    assert refused.status_code == 409
    # finishing twice is refused, telling how the record stands
    again = world.post(f"/api/pours/{run_minor['pour_id']}/finish", who="admin",
                       json={"finished_at": world.now_iso(), "volume_poured_m3": 16.2})
    assert again.status_code == 409


def test_project_specification_override_makes_volume_grade_stricter(world):
    # The second customer's project has no other tests depending on its defaults.
    second = "second"
    p = world.second_project_id
    plan = world.ok(world.post("/api/pours", who=second, json=world.pour_payload(p)))
    assert plan["net_planned_volume_m3"] == 16.8
    ir = world.create_ir(plan["pour_id"], who=second)
    world.record_result(ir["ir_id"], "ACCEPTED", who=second)
    world.ok(world.post(f"/api/pours/{plan['pour_id']}/start", who=second, json={"started_at": world.now_iso()}))
    baseline = world.ok(world.post(f"/api/pours/{plan['pour_id']}/finish", who=second,
                                   json={"finished_at": world.now_iso(), "volume_poured_m3": 16.2}))
    assert baseline["deviation_grade"] == "minor"

    # Project specifies a stricter 2% threshold with its source.
    override = world.ok(world.put(f"/api/projects/{p}/settings", who=second,
                                  json={"key": "volume_minor_percent", "value": 2,
                                        "source": "Project Specification Section 16"}))
    assert override["applies_stricter"] is True
    assert override["value"] == 2
    settings_read = world.ok(world.get(f"/api/projects/{p}/settings", who=second))
    assert settings_read["effective_settings"]["volume_minor_percent"]["value"] == 2
    assert settings_read["effective_settings"]["volume_minor_percent"]["from"] == "project"
    assert settings_read["effective_settings"]["volume_minor_percent"]["source"] == "Project Specification Section 16"

    # The same 3.6% shortfall is now graded against the stricter project figure: 3.6% >= 2% -> major.
    plan2 = world.ok(world.post("/api/pours", who=second, json=world.pour_payload(p)))
    ir2 = world.create_ir(plan2["pour_id"], who=second)
    world.record_result(ir2["ir_id"], "ACCEPTED", who=second)
    world.ok(world.post(f"/api/pours/{plan2['pour_id']}/start", who=second, json={"started_at": world.now_iso()}))
    stronger = world.ok(world.post(f"/api/pours/{plan2['pour_id']}/finish", who=second,
                                   json={"finished_at": world.now_iso(), "volume_poured_m3": 16.2}))
    assert stronger["difference_percent"] > 3 and stronger["deviation_grade"] == "major"
    assert stronger["ncr_id"]

    # A weaker project figure (20%) does not replace the stricter general 10% figure.
    weaker = world.ok(world.put(f"/api/projects/{p}/settings", who=second,
                                json={"key": "volume_minor_percent", "value": 20,
                                      "source": "Draft note"}))
    assert weaker["applies_stricter"] is False
    still = world.ok(world.get(f"/api/projects/{p}/settings", who=second))
    # The later project figure counts as the last one; being weaker than the general 10% it does not replace it.
    assert still["effective_settings"]["volume_minor_percent"]["value"] == 10
    assert still["effective_settings"]["volume_minor_percent"]["from"] == "builtin"

    bad_key = world.put(f"/api/projects/{p}/settings", who=second,
                        json={"key": "not_a_key", "value": 1, "source": "x"})
    assert bad_key.status_code == 422 and bad_key.json()["field"] == "key"


def test_readings_api_exact_mass_limit_missing_values_and_refusals(world):
    p1 = world.project_id
    run = world.started_pour(p1, who="admin", mass_concrete=True)
    pour_id = run["pour_id"]

    # Exact boundary 45.7 - 25.7 is 20.0 and passes; 68/45 difference 23 is a risk; 66/48 no risk; core 72 risk.
    recorded = world.add_readings(pour_id, [28, 30, 31, 33], [12, 12, 12, 12],
                                  who="admin", core=[45.7, 68, 66, 72], surface=[25.7, 45, 48, 60])
    risks = recorded["risks"]
    assert risks[0]["difference_c"] == 20.0 and risks[0]["risk"] is False
    assert risks[1]["difference_c"] == 23.0 and risks[1]["risk"] is True
    assert risks[1]["core_exceeded"] is False and risks[1]["diff_exceeded"] is True
    assert risks[2]["difference_c"] == 18.0 and risks[2]["risk"] is False
    assert risks[3]["core_exceeded"] is True and risks[3]["risk"] is True
    assert recorded["any_risk"] is True
    assert recorded["max_difference_c"] == 23.0
    assert recorded["sequence_start"] == 1 and len(recorded["reading_ids"]) == 4

    read = world.ok(world.get(f"/api/pours/{pour_id}", who="admin"))
    assert read["temperature_monitoring"]["readings_count"] == 4
    assert sum(1 for r in read["formula_results"] if r["formula_key"] == "formula_7") == 4

    # missing core/surface values are shown as missing, never filled in
    run_missing = world.started_pour(p1, who="admin", mass_concrete=True)
    missing = world.add_readings(run_missing["pour_id"], [30, 31], [12, 12], who="admin")
    assert missing["any_risk"] is False
    assert any("core_temperatures_c[0]" in m for m in missing["missing_values"])
    assert any("surface_temperatures_c[1]" in m for m in missing["missing_values"])

    # Mismatched list lengths and values outside -30..100 are refused
    mismatch = world.post(f"/api/pours/{pour_id}/temperature-readings", who="admin",
                          json={"temperatures_c": [28, 30], "duration_hours": [12],
                                "recorded_at": world.now_iso()})
    assert mismatch.status_code == 422 and mismatch.json()["field"] == "duration_hours"
    too_hot = world.post(f"/api/pours/{pour_id}/temperature-readings", who="admin",
                         json={"temperatures_c": [101], "duration_hours": [1], "recorded_at": world.now_iso()})
    assert too_hot.status_code == 422 and too_hot.json()["field"] == "temperatures_c"
    too_cold = world.post(f"/api/pours/{pour_id}/temperature-readings", who="admin",
                          json={"temperatures_c": [-31], "duration_hours": [1], "recorded_at": world.now_iso()})
    assert too_cold.status_code == 422 and too_cold.json()["field"] == "temperatures_c"
    zero_h = world.post(f"/api/pours/{pour_id}/temperature-readings", who="admin",
                        json={"temperatures_c": [20], "duration_hours": [0], "recorded_at": world.now_iso()})
    assert zero_h.status_code == 422 and zero_h.json()["field"] == "duration_hours"

    # Reading before the pour has started is refused
    planned = world.plan_pour(p1, who="admin")
    early = world.post(f"/api/pours/{planned['pour_id']}/temperature-readings", who="admin",
                       json={"temperatures_c": [20], "duration_hours": [12], "recorded_at": world.now_iso()})
    assert early.status_code == 409


def test_mass_concrete_correction_keeps_old_and_restates(world):
    p1 = world.project_id
    run = world.started_pour(p1, who="admin", mass_concrete=True)
    pour_id = run["pour_id"]
    rec = world.add_readings(pour_id, [28, 32], [12, 12], who="admin", core=[68, 50], surface=[45, 30])
    reading_id = rec["first_reading_id"]
    assert rec["risks"][0]["risk"] is True

    # correct the core temperature with a reason: a new entry is made, the old one stays in history
    corr = world.ok(world.post(f"/api/temperature-readings/{reading_id}/corrections", who="admin",
                               json={"field_name": "core_temperature_c", "corrected_value": 60,
                                     "reason": "Thermocouple was mislabelled"}))
    assert corr["previous_value"] == "68" and corr["new_value"] == "60"
    assert corr["reason"] if "reason" in corr else True
    # old reading already corrected may not be corrected again
    again = world.post(f"/api/temperature-readings/{reading_id}/corrections", who="admin",
                       json={"field_name": "core_temperature_c", "corrected_value": 61, "reason": "again"})
    assert again.status_code == 409

    # invalid corrections are refused by field
    bad_field = world.post(f"/api/temperature-readings/{reading_id}/corrections", who="admin",
                           json={"field_name": "nope", "corrected_value": 1, "reason": "x"})
    assert bad_field.status_code == 422 and bad_field.json()["field"] == "field_name"
    no_reason = world.post(f"/api/temperature-readings/{reading_id}/corrections", who="admin",
                           json={"field_name": "core_temperature_c", "corrected_value": 1})
    assert no_reason.status_code == 422 and no_reason.json()["field"] == "reason"

    # The old formula 7 result still stands beside the corrected one.
    read = world.ok(world.get(f"/api/pours/{pour_id}", who="admin"))
    f7 = [r for r in read["formula_results"] if r["formula_key"] == "formula_7"]
    assert len(f7) >= 3  # two original readings plus the corrected one


def test_early_strength_api_examples_defaults_label_and_no_temperatures(world):
    p1 = world.project_id
    # Refused when no temperatures were recorded.
    empty = world.started_pour(p1, who="admin")
    refused = world.post(f"/api/pours/{empty['pour_id']}/early-strength", who="admin", json={})
    assert refused.status_code == 422 and refused.json()["field"] == "temperatures_c"

    run = world.started_pour(p1, who="admin", grade="C30/37")
    world.add_readings(run["pour_id"], [28, 34, 31], [12, 12, 12], who="admin")
    result = world.ok(world.post(f"/api/pours/{run['pour_id']}/early-strength", who="admin", json={}))
    assert result["maturity_index"] == 1476
    assert result["equivalent_age_days"] == 2.05
    assert result["early_strength_nmm2"] == 10.7
    assert result["display_strength_share"] == "35.7%"
    assert result["is_acceptance_result"] is False
    assert "not an acceptance result" in result["label"].lower()
    assert result["unit"] == "N/mm2"
    assert "MI = sum" in result["formula"]
    defaults = {d["key"]: d for d in result["defaults_used"]}
    assert defaults["maturity_datum_c"]["value"] == "-10" and "Nurse-Saul" in defaults["maturity_datum_c"]["source"]
    assert defaults["maturity_reference_c"]["value"] == "20"
    assert defaults["maturity_a_days"]["value"] == "4.0" and "ACI 209R" in defaults["maturity_a_days"]["source"]
    assert defaults["maturity_b"]["value"] == "0.85"
    assert result["input_temperature_count"] == 3

    # second worked example 18 degC for 12 hours, C30/37 -> 3.2 N/mm2
    run2 = world.started_pour(p1, who="admin", grade="C30/37")
    world.add_readings(run2["pour_id"], [18], [12], who="admin")
    result2 = world.ok(world.post(f"/api/pours/{run2['pour_id']}/early-strength", who="admin", json={}))
    assert result2["maturity_index"] == 336
    assert result2["early_strength_nmm2"] == 3.2

    # third worked example C40/50 25,30,28 for 12h -> 13.5
    run3 = world.started_pour(p1, who="admin", grade="C40/50")
    world.add_readings(run3["pour_id"], [25, 30, 28], [12, 12, 12], who="admin")
    result3 = world.ok(world.post(f"/api/pours/{run3['pour_id']}/early-strength", who="admin", json={}))
    assert result3["early_strength_nmm2"] == 13.5

    # Stored provenance: latest formula result carries inputs and defaults; an earlier result is not overwritten
    again = world.ok(world.post(f"/api/pours/{run['pour_id']}/early-strength", who="admin", json={}))
    assert again["result_id"] != result["result_id"]
    read = world.ok(world.get(f"/api/pours/{run['pour_id']}", who="admin"))
    f3 = [r for r in read["formula_results"] if r["formula_key"] == "formula_3"]
    assert len(f3) == 2
    superseding = [r for r in f3 if r["result_id"] == again["result_id"]][0]
    assert superseding["supersedes_result_id"] == result["result_id"]
    assert superseding["inputs"]["temperatures_c"] == ["28", "34", "31"]
    assert any(d["key"] == "maturity_datum_c" for d in superseding["defaults_used"])


def test_early_strength_follows_project_override_and_keeps_old_result_provenance(world):
    # Second customer's project: set a project specification figure stricter than the default a=4.0
    second = "second"
    p = world.second_project_id
    plan = world.ok(world.post("/api/pours", who=second, json=world.pour_payload(p, concrete_grade="C30/37")))
    ir = world.create_ir(plan["pour_id"], who=second)
    world.record_result(ir["ir_id"], "ACCEPTED", who=second)
    world.ok(world.post(f"/api/pours/{plan['pour_id']}/start", who=second, json={"started_at": world.now_iso()}))
    world.add_readings(plan["pour_id"], [28, 34, 31], [12, 12, 12], who=second)
    before = world.ok(world.post(f"/api/pours/{plan['pour_id']}/early-strength", who=second, json={}))
    assert before["early_strength_nmm2"] == 10.7 and before["overrides_used"] == []

    world.ok(world.put(f"/api/projects/{p}/settings", who=second,
                       json={"key": "maturity_a_days", "value": 5, "source": "Project Specification Section 12"}))
    after = world.ok(world.post(f"/api/pours/{plan['pour_id']}/early-strength", who=second, json={}))
    assert after["overrides_used"] and after["overrides_used"][0]["key"] == "maturity_a_days"
    assert after["overrides_used"][0]["value"] == "5" and after["overrides_used"][0]["source"] == "Project Specification Section 12"
    assert "maturity_a_days" not in {d["key"] for d in after["defaults_used"]}
    assert after["early_strength_nmm2"] < before["early_strength_nmm2"]

    # The first result keeps the figure used on the day (a = 4.0)
    read = world.ok(world.get(f"/api/pours/{plan['pour_id']}", who=second))
    f3 = {r["result_id"]: r for r in read["formula_results"] if r["formula_key"] == "formula_3"}
    assert f3[before["result_id"]]["inputs"]["a_days"] == "4.0"
    assert f3[after["result_id"]]["inputs"]["a_days"] == "5"
    assert f3[after["result_id"]]["supersedes_result_id"] == before["result_id"]


def test_curing_time_formula_8_api_redirect_overrides_and_refusals(world):
    p1 = world.project_id
    general = world.ok(world.post("/api/curing-time", who="admin",
                                  json={"target_share": 0.70, "project_id": p1}))
    assert general["days"] == 6.91
    assert general["share"] == 0.7
    assert general["refused"] is False and general["redirect_to_early_strength"] is False
    assert general["result_id"]
    assert general["constants_used"]["a_days"] == 4 and general["constants_used"]["b"] == 0.85
    assert "standard moist curing" in general["note"].lower()

    # A pour with no temperatures gives the formula 8 estimate
    run = world.started_pour(p1, who="admin")
    no_temps = world.ok(world.post("/api/curing-time", who="admin",
                                   json={"target_share": 0.75, "pour_id": run["pour_id"]}))
    assert no_temps["refused"] is False and no_temps["temperatures_present"] is False
    assert no_temps["days"] > 0

    # The same pour with recorded temperatures redirects to early strength and refuses the estimate
    world.add_readings(run["pour_id"], [28], [12], who="admin")
    redirected = world.ok(world.post("/api/curing-time", who="admin",
                                     json={"target_share": 0.75, "pour_id": run["pour_id"]}))
    assert redirected["refused"] is True
    assert redirected["redirect_to_early_strength"] is True
    assert redirected["temperatures_present"] is True
    assert redirected["days"] is None and redirected["result_id"] is None
    assert "early-strength" in redirected["note"]

    for bad in (0, 1.01, -0.2):
        r = world.post("/api/curing-time", who="admin", json={"target_share": bad, "project_id": p1})
        assert r.status_code == 422 and r.json()["field"] == "target_share"

    # On the second customer project: a stricter project a and b apply; with b = 1 a share of 1 is never reached.
    second = "second"
    p = world.second_project_id
    world.ok(world.put(f"/api/projects/{p}/settings", who=second,
                       json={"key": "maturity_a_days", "value": 5, "source": "Project Specification Section 12"}))
    world.ok(world.put(f"/api/projects/{p}/settings", who=second,
                       json={"key": "maturity_b", "value": 1, "source": "Project Specification Section 12"}))
    overridden = world.ok(world.post("/api/curing-time", who=second,
                                     json={"target_share": 0.5, "project_id": p}))
    assert overridden["constants_used"]["a_days"] == 5 and overridden["constants_used"]["b"] == 1
    assert overridden["days"] == 5.0  # 5 * 0.5 / (1 - 1*0.5)
    assert any(o["key"] == "maturity_a_days" for o in overridden["overrides_used"])
    never = world.post("/api/curing-time", who=second, json={"target_share": 1, "project_id": p})
    assert never.status_code == 422 and never.json()["field"] == "target_share"
    assert "never reached" in never.json()["detail"].lower()


def test_striking_api_cases_special_approval_withdrawal_and_self_decision_rule(world):
    p1 = world.project_id
    # Case A: temps give 10.7 N/mm2; proposed 36 h; designer 5 -> formwork may come off at 36 h.
    run = world.started_pour(p1, who="admin", grade="C30/37")
    world.add_readings(run["pour_id"], [28, 34, 31], [12, 12, 12], who="admin")
    early = world.ok(world.post(f"/api/pours/{run['pour_id']}/early-strength", who="admin", json={}))
    case_a = world.ok(world.post(f"/api/pours/{run['pour_id']}/formwork-striking", who="admin",
                                 json={"proposed_hours": 36, "strength_source": "early_strength",
                                       "designer_required_nmm2": 5}))
    assert case_a["H_hours"] == 36 and case_a["strength_met"] is True
    assert case_a["strength_provenance_id"] == early["result_id"]
    assert "may be struck at 36" in case_a["answer"]

    # Case B: a good strength never lowers the time; proposed 10 h raised to the 12 h floor
    case_b = world.ok(world.post(f"/api/pours/{run['pour_id']}/formwork-striking", who="admin",
                                 json={"proposed_hours": 10, "strength_source": "early_strength",
                                       "designer_required_nmm2": 5}))
    assert case_b["H_hours"] == 12 and case_b["strength_met"] is True
    assert "raised to 12" in case_b["answer"]
    assert case_b["superseded_assessment_id"] == case_a["assessment_id"]

    # Case C: the time has passed but the strength is too low; 3.2 passes surface 3.0 but fails designer 5
    low_run = world.started_pour(p1, who="admin", grade="C30/37")
    world.add_readings(low_run["pour_id"], [18], [12], who="admin")
    world.ok(world.post(f"/api/pours/{low_run['pour_id']}/early-strength", who="admin", json={}))
    case_c = world.ok(world.post(f"/api/pours/{low_run['pour_id']}/formwork-striking", who="admin",
                                 json={"proposed_hours": 12, "strength_source": "early_strength",
                                       "designer_required_nmm2": 5}))
    assert case_c["H_hours"] == 12 and case_c["strength_met"] is False
    assert "designer_required" in case_c["failed_checks"]
    assert "stays" in case_c["answer"].lower() and "5" in case_c["answer"]

    # A longer project time is used; strength never lowers it
    with_project = world.ok(world.post(f"/api/pours/{run['pour_id']}/formwork-striking", who="admin",
                                       json={"proposed_hours": 12, "project_min_hours": 24,
                                             "strength_source": "recorded_result",
                                             "strength_at_striking_nmm2": 9, "designer_required_nmm2": 5}))
    assert with_project["H_hours"] == 24 and with_project["strength_met"] is True

    # No strength (source none) -> a time only, strength not proven
    not_proven = world.ok(world.post(f"/api/pours/{run['pour_id']}/formwork-striking", who="admin",
                                     json={"proposed_hours": 8, "strength_source": "none",
                                           "designer_required_nmm2": 5}))
    assert not_proven["H_hours"] == 12 and not_proven["strength_met"] is False
    assert "strength_not_proven" in not_proven["failed_checks"]
    assert "strength not proven" in not_proven["answer"].lower()

    # Fixed set and missing field refusals
    bad_source = world.post(f"/api/pours/{run['pour_id']}/formwork-striking", who="admin",
                            json={"proposed_hours": 12, "strength_source": "guess"})
    assert bad_source.status_code == 422 and bad_source.json()["field"] == "strength_source"
    missing_fc = world.post(f"/api/pours/{run['pour_id']}/formwork-striking", who="admin",
                            json={"proposed_hours": 12, "strength_source": "recorded_result"})
    assert missing_fc.status_code == 422 and missing_fc.json()["field"] == "strength_at_striking_nmm2"

    # Case: special approval from another supervising engineer; floor becomes 8 h; proposed 6 raised to 8
    p2 = world.project2_id
    role_run = world.started_pour(p2, contractor="contractor", engineer="engineer", grade="C30/37")
    world.add_readings(role_run["pour_id"], [28, 34, 31], [12, 12, 12], who="contractor")
    world.ok(world.post(f"/api/pours/{role_run['pour_id']}/early-strength", who="contractor", json={}))
    approval_req = world.ok(world.post(f"/api/pours/{role_run['pour_id']}/striking-approval-requests",
                                       who="contractor", json={"reason": "Need to strike at 8 hours",
                                                               "expires_in_hours": 24}))
    assert approval_req["status"] == "pending" and approval_req["expires_at"]
    approval = world.ok(world.post(f"/api/striking-approval-requests/{approval_req['approval_request_id']}/decide",
                                   who="engineer",
                                   json={"decision": "APPROVED", "reference": "ENG-001", "note": "approved"}))
    assert approval["status"] == "active" and approval["reference"] == "ENG-001"
    assert approval["same_person"] is False

    special = world.ok(world.post(f"/api/pours/{role_run['pour_id']}/formwork-striking", who="contractor",
                                  json={"proposed_hours": 6, "strength_source": "early_strength",
                                        "designer_required_nmm2": 5}))
    assert special["floor_hours"] == 8 and special["H_hours"] == 8
    assert special["special_approval_used"] is True and special["strength_met"] is True

    # An approval can be taken back with a reason; dependent assessments are reopened
    withdrawn = world.ok(world.post(f"/api/approvals/{approval['approval_id']}/withdraw", who="engineer",
                                    json={"reason": "Engineer withdrew the concession"}))
    assert withdrawn["status"] == "withdrawn" and withdrawn["reason"]
    assert special["assessment_id"] in withdrawn["restated_assessments"]
    no_longer = world.ok(world.post(f"/api/pours/{role_run['pour_id']}/formwork-striking", who="contractor",
                                    json={"proposed_hours": 6, "strength_source": "early_strength",
                                          "designer_required_nmm2": 5}))
    assert no_longer["floor_hours"] == 12 and no_longer["special_approval_used"] is False

    # Nobody decides their own approval request while another holder of the role exists (project 2).
    eng_req = world.ok(world.post(f"/api/pours/{role_run['pour_id']}/striking-approval-requests", who="engineer",
                                  json={"reason": "Self request"}))
    self_decide = world.post(f"/api/striking-approval-requests/{eng_req['approval_request_id']}/decide",
                             who="engineer", json={"decision": "APPROVED", "reference": "ENG-002"})
    assert self_decide.status_code == 403

    # Where there is nobody else (project 1, admin is the sole holder), the same-person decision is recorded.
    sole_req = world.ok(world.post(f"/api/pours/{run['pour_id']}/striking-approval-requests", who="admin",
                                   json={"reason": "Sole practitioner request"}))
    sole_dec = world.ok(world.post(f"/api/striking-approval-requests/{sole_req['approval_request_id']}/decide",
                                   who="admin", json={"decision": "APPROVED", "reference": "SOLE-001"}))
    assert sole_dec["same_person"] is True and sole_dec["status"] == "active"
    world.ok(world.post(f"/api/approvals/{sole_dec['approval_id']}/withdraw", who="admin",
                        json={"reason": "no longer needed"}))

    # Approval refusals: bad decision set, missing reference, missing reason on withdrawal
    bad_dec = world.post(f"/api/striking-approval-requests/{sole_req['approval_request_id']}/decide", who="admin",
                         json={"decision": "MAYBE", "reference": "X"})
    assert bad_dec.status_code == 422 and bad_dec.json()["field"] == "decision"
    no_ref = world.post(f"/api/striking-approval-requests/{sole_req['approval_request_id']}/decide", who="admin",
                        json={"decision": "APPROVED"})
    assert no_ref.status_code == 422 and no_ref.json()["field"] == "reference"
    no_withdraw_reason = world.post(f"/api/approvals/{sole_dec['approval_id']}/withdraw", who="admin", json={})
    assert no_withdraw_reason.status_code == 422 and no_withdraw_reason.json()["field"] == "reason"


def test_cylinder_strength_formula_5_api_defaults_count_rules_and_corrections(world):
    p2 = world.project2_id
    run = world.started_pour(p2, contractor="contractor", engineer="engineer", grade="C30/37")
    pour_id = run["pour_id"]

    # 560 kN and 548 kN on 150 mm make one test of 31.35 N/mm2 (31.69 and 31.01); diameters/heights defaulted
    recorded = world.ok(world.post(f"/api/pours/{pour_id}/cylinder-tests", who="contractor", json={
        "grade": "C30/37", "specimen_type": "cylinder",
        "samples": [{"age_days": 28, "sampling_date": "2026-11-01",
                     "specimens": [{"failure_load_kn": 560}, {"failure_load_kn": 548}]}],
    }))
    assert recorded["averages"] == [31.35]
    assert recorded["diameter_default_used"] is True and recorded["height_default_used"] is True
    assert recorded["specimen_count_total"] == 2
    first_test_id = recorded["first_test_id"]

    read = world.ok(world.get(f"/api/cylinder-tests/{first_test_id}", who="contractor"))
    assert read["average_strength_nmm2"] == 31.35
    assert read["specimen_strengths"] == [31.69, 31.01]
    assert len(read["correction_history"]) == 1 and read["correction_history"][0]["is_current"] is True
    assert read["acceptance_status"] == "not assessed"

    # One cylinder is never a test
    one = world.post(f"/api/pours/{pour_id}/cylinder-tests", who="contractor", json={
        "grade": "C30/37", "specimen_type": "cylinder",
        "samples": [{"age_days": 28, "sampling_date": "2026-11-01",
                     "specimens": [{"failure_load_kn": 560, "diameter_mm": 150, "height_mm": 300}]}]})
    assert one.status_code == 422
    # 100 x 200 mm needs at least three cylinders; below 150 mm needs at least three
    short_100 = world.post(f"/api/pours/{pour_id}/cylinder-tests", who="contractor", json={
        "grade": "C30/37", "specimen_type": "cylinder",
        "samples": [{"age_days": 28, "sampling_date": "2026-11-01",
                     "specimens": [{"failure_load_kn": 250, "diameter_mm": 100, "height_mm": 200},
                                   {"failure_load_kn": 250, "diameter_mm": 100, "height_mm": 200}]}]})
    assert short_100.status_code == 422
    three_100 = world.ok(world.post(f"/api/pours/{pour_id}/cylinder-tests", who="contractor", json={
        "grade": "C30/37", "specimen_type": "cylinder",
        "samples": [{"age_days": 28, "sampling_date": "2026-11-04",
                     "specimens": [{"failure_load_kn": 250, "diameter_mm": 100, "height_mm": 200},
                                   {"failure_load_kn": 250, "diameter_mm": 100, "height_mm": 200},
                                   {"failure_load_kn": 250, "diameter_mm": 100, "height_mm": 200}]}]}))
    assert three_100["averages"] == [31.83]

    # Cube or core input is refused: specimen_type accepts cylinder only
    for wrong_type in ("cube", "core"):
        r = world.post(f"/api/pours/{pour_id}/cylinder-tests", who="contractor", json={
            "grade": "C30/37", "specimen_type": wrong_type,
            "samples": [{"age_days": 28, "sampling_date": "2026-11-01",
                         "specimens": [{"failure_load_kn": 560, "diameter_mm": 150, "height_mm": 300},
                                       {"failure_load_kn": 560, "diameter_mm": 150, "height_mm": 300}]}]})
        assert r.status_code == 422 and r.json()["field"] == "specimen_type"

    # Accepted diameters 100 to 300; failure loads above zero; sampling date never in the future
    bad_d = world.post(f"/api/pours/{pour_id}/cylinder-tests", who="contractor", json={
        "grade": "C30/37", "specimen_type": "cylinder",
        "samples": [{"age_days": 28, "sampling_date": "2026-11-01",
                     "specimens": [{"failure_load_kn": 500, "diameter_mm": 99, "height_mm": 300},
                                   {"failure_load_kn": 500, "diameter_mm": 99, "height_mm": 300}]}]})
    assert bad_d.status_code == 422 and bad_d.json()["field"] == "samples"
    future = world.post(f"/api/pours/{pour_id}/cylinder-tests", who="contractor", json={
        "grade": "C30/37", "specimen_type": "cylinder",
        "samples": [{"age_days": 28, "sampling_date": "2999-01-01",
                     "specimens": [{"failure_load_kn": 500, "diameter_mm": 150, "height_mm": 300},
                                   {"failure_load_kn": 500, "diameter_mm": 150, "height_mm": 300}]}]})
    assert future.status_code == 422

    # Correction: a new version with a reason; the old stays visible; every rolling average restated
    corr = world.ok(world.post(f"/api/cylinder-tests/{first_test_id}/corrections", who="contractor",
                               json={"field_name": "failure_load_kn_1", "corrected_value": "565",
                                     "reason": "Transcription error in lab sheet"}))
    assert corr["previous_test_id"] == first_test_id and corr["new_test_id"] != first_test_id
    assert corr["new_average_strength_nmm2"] == 31.49  # (31.97 + 31.01) / 2
    history = world.ok(world.get(f"/api/cylinder-tests/{first_test_id}", who="contractor"))["correction_history"]
    assert len(history) == 2
    old_version = [h for h in history if h["test_id"] == first_test_id][0]
    new_version = [h for h in history if h["test_id"] == corr["new_test_id"]][0]
    assert old_version["is_current"] is False and new_version["is_current"] is True
    assert new_version["correction_field"] == "failure_load_kn_1"
    assert new_version["correction_reason"] == "Transcription error in lab sheet"

    # Second correction on an already superseded test is refused; missing reason refused by field
    stale = world.post(f"/api/cylinder-tests/{first_test_id}/corrections", who="contractor",
                       json={"field_name": "failure_load_kn_1", "corrected_value": 566, "reason": "again"})
    assert stale.status_code == 409
    no_reason = world.post(f"/api/cylinder-tests/{corr['new_test_id']}/corrections", who="contractor",
                           json={"field_name": "failure_load_kn_1", "corrected_value": 566})
    assert no_reason.status_code == 422 and no_reason.json()["field"] == "reason"


def test_strength_acceptance_formula_6_api_examples_not_accepted_ncr_and_restatement(world):
    p2 = world.project2_id
    # C30/37 accepted example: three tests 31.4, 27.9, 32.6 (dates out of order on purpose)
    def load_for(strength: float) -> float:
        # P kN = strength * area / 1000, area for 150 mm cylinder
        import math
        area = math.pi / 4 * 150 * 150
        return round(strength * area / 1000.0, 3)

    run_ok = world.started_pour(p2, contractor="contractor", engineer="engineer", grade="C30/37")
    created_ok = world.ok(world.post(f"/api/pours/{run_ok['pour_id']}/cylinder-tests", who="contractor", json={
        "grade": "C30/37", "specimen_type": "cylinder",
        "samples": [
            {"age_days": 28, "sampling_date": "2026-11-03", "specimens": [
                {"failure_load_kn": load_for(32.6), "diameter_mm": 150, "height_mm": 300},
                {"failure_load_kn": load_for(32.6), "diameter_mm": 150, "height_mm": 300}]},
            {"age_days": 28, "sampling_date": "2026-11-01", "specimens": [
                {"failure_load_kn": load_for(31.4), "diameter_mm": 150, "height_mm": 300},
                {"failure_load_kn": load_for(31.4), "diameter_mm": 150, "height_mm": 300}]},
            {"age_days": 28, "sampling_date": "2026-11-02", "specimens": [
                {"failure_load_kn": load_for(27.9), "diameter_mm": 150, "height_mm": 300},
                {"failure_load_kn": load_for(27.9), "diameter_mm": 150, "height_mm": 300}]},
        ],
    }))
    acc_ok = world.ok(world.post(f"/api/pours/{run_ok['pour_id']}/strength-acceptance", who="engineer",
                                 json={"idempotency_key": f"acc-{uuid.uuid4().hex}"}))
    assert acc_ok["status"] == "accepted"
    assert acc_ok["check1_pass"] is True and acc_ok["check2_pass"] is True
    assert round(acc_ok["rolling_average"], 2) == 30.63
    assert acc_ok["min_single_allowed"] == 26.5
    assert acc_ok["tests_count"] == 3 and acc_ok["ncr_id"] is None

    # C30/37 failing example: 31.4, 26.2, 33.0 -> average passes, one single test fails -> not accepted + NCR
    run_fail = world.started_pour(p2, contractor="contractor", engineer="engineer", grade="C30/37")
    created_fail = world.ok(world.post(f"/api/pours/{run_fail['pour_id']}/cylinder-tests", who="contractor", json={
        "grade": "C30/37", "specimen_type": "cylinder",
        "samples": [
            {"age_days": 28, "sampling_date": "2026-11-01", "specimens": [
                {"failure_load_kn": load_for(31.4)}, {"failure_load_kn": load_for(31.4)}]},
            {"age_days": 28, "sampling_date": "2026-11-02", "specimens": [
                {"failure_load_kn": load_for(26.2)}, {"failure_load_kn": load_for(26.2)}]},
            {"age_days": 28, "sampling_date": "2026-11-03", "specimens": [
                {"failure_load_kn": load_for(33.0)}, {"failure_load_kn": load_for(33.0)}]},
        ],
    }))
    low_test_id = created_fail["test_ids"][1]
    acc_fail = world.ok(world.post(f"/api/pours/{run_fail['pour_id']}/strength-acceptance", who="engineer",
                                   json={"idempotency_key": f"acc-{uuid.uuid4().hex}"}))
    assert acc_fail["status"] == "not accepted"
    assert acc_fail["check1_pass"] is True and acc_fail["check2_pass"] is False
    assert low_test_id in acc_fail["failing_test_ids"]
    assert acc_fail["ncr_id"]
    ncr = world.ok(world.get(f"/api/nonconformances/{acc_fail['ncr_id']}", who="contractor"))
    assert ncr["pour_id"] == run_fail["pour_id"] and ncr["status"] == "RAISED"
    assert "Strength not accepted" in ncr["defect_type"]
    read_test = world.ok(world.get(f"/api/cylinder-tests/{low_test_id}", who="contractor"))
    assert read_test["acceptance_status"] == "not accepted"

    # Correcting the failing test reruns the acceptance and restates the acceptance record
    corrected = world.ok(world.post(f"/api/cylinder-tests/{low_test_id}/corrections", who="contractor",
                                    json={"field_name": "failure_load_kn_1", "corrected_value": str(load_for(28.0)),
                                          "reason": "Wrong cylinder load entered"}))
    assert corrected["restated_acceptance_ids"]
    assert corrected["new_average_strength_nmm2"] != 26.2

    # Fewer than three tests: not enough tests yet; one failing single test is not accepted
    run_short = world.started_pour(p2, contractor="contractor", engineer="engineer", grade="C30/37")
    world.ok(world.post(f"/api/pours/{run_short['pour_id']}/cylinder-tests", who="contractor", json={
        "grade": "C30/37", "specimen_type": "cylinder",
        "samples": [{"age_days": 28, "sampling_date": "2026-11-01", "specimens": [
            {"failure_load_kn": load_for(31.0)}, {"failure_load_kn": load_for(31.0)}]}]}))
    short = world.ok(world.post(f"/api/pours/{run_short['pour_id']}/strength-acceptance", who="engineer", json={}))
    assert short["status"] == "not enough tests yet" and short["ncr_id"] is None

    run_short_fail = world.started_pour(p2, contractor="contractor", engineer="engineer", grade="C30/37")
    world.ok(world.post(f"/api/pours/{run_short_fail['pour_id']}/cylinder-tests", who="contractor", json={
        "grade": "C30/37", "specimen_type": "cylinder",
        "samples": [{"age_days": 28, "sampling_date": "2026-11-01", "specimens": [
            {"failure_load_kn": load_for(26.0)}, {"failure_load_kn": load_for(26.0)}]}]}))
    short_fail = world.ok(world.post(f"/api/pours/{run_short_fail['pour_id']}/strength-acceptance",
                                     who="engineer", json={}))
    assert short_fail["status"] == "not accepted" and short_fail["ncr_id"]

    # C40/50: above 35 N/mm2 the single-test limit is 0.90 x fck = 36.0
    run_c40 = world.started_pour(p2, contractor="contractor", engineer="engineer", grade="C40/50")
    world.ok(world.post(f"/api/pours/{run_c40['pour_id']}/cylinder-tests", who="contractor", json={
        "grade": "C40/50", "specimen_type": "cylinder",
        "samples": [
            {"age_days": 28, "sampling_date": "2026-11-01", "specimens": [
                {"failure_load_kn": load_for(46.0)}, {"failure_load_kn": load_for(46.0)}]},
            {"age_days": 28, "sampling_date": "2026-11-02", "specimens": [
                {"failure_load_kn": load_for(37.5)}, {"failure_load_kn": load_for(37.5)}]},
            {"age_days": 28, "sampling_date": "2026-11-03", "specimens": [
                {"failure_load_kn": load_for(39.0)}, {"failure_load_kn": load_for(39.0)}]},
        ]}))
    acc_high = world.ok(world.post(f"/api/pours/{run_c40['pour_id']}/strength-acceptance", who="engineer", json={}))
    assert acc_high["status"] == "accepted" and acc_high["min_single_allowed"] == 36.0
    assert round(acc_high["rolling_average"], 2) == 40.83


def test_formula_provenance_restatement_and_immutability(world):
    # Changing an administrative default later does not change a result already stored.
    second = "second"
    p = world.second_project_id
    plan = world.ok(world.post("/api/pours", who=second, json=world.pour_payload(p, concrete_grade="C30/37")))
    ir = world.create_ir(plan["pour_id"], who=second)
    world.record_result(ir["ir_id"], "ACCEPTED", who=second)
    world.ok(world.post(f"/api/pours/{plan['pour_id']}/start", who=second, json={"started_at": world.now_iso()}))
    world.add_readings(plan["pour_id"], [28, 34, 31], [12, 12, 12], who=second)
    first = world.ok(world.post(f"/api/pours/{plan['pour_id']}/early-strength", who=second, json={}))
    assert first["early_strength_nmm2"] > 0

    # Administrator adds a dated default with its source; the new result uses it and names the override.
    changed = world.ok(world.put("/api/admin/settings/limits", who=second,
                                 json={"key": "maturity_reference_c", "value": 25, "source": "Site rule change",
                                       "effective_from": "2024-01-01"}))
    assert changed["version"] == 1 and changed["value"] == 25
    limits_read = world.ok(world.get("/api/admin/settings/limits", who=second))
    assert limits_read["settings"]["maturity_reference_c"]["value"] == 25
    assert limits_read["settings"]["maturity_reference_c"]["source"] == "Site rule change"
    assert any(v["setting_id"] == changed["setting_id"] for v in limits_read["versions"])
    # invalid key, missing source and out-of-range value are refused naming the field
    bad_key = world.put("/api/admin/settings/limits", who=second, json={"key": "nope", "value": 1, "source": "x"})
    assert bad_key.status_code == 422 and bad_key.json()["field"] == "key"
    bad_source = world.put("/api/admin/settings/limits", who=second,
                           json={"key": "maturity_reference_c", "value": 21, "source": "UNKNOWN"})
    assert bad_source.status_code == 422 and bad_source.json()["field"] == "source"
    bad_value = world.put("/api/admin/settings/limits", who=second,
                          json={"key": "maturity_reference_c", "value": 0, "source": "x"})
    assert bad_value.status_code == 422 and bad_value.json()["field"] == "value"

    second_result = world.ok(world.post(f"/api/pours/{plan['pour_id']}/early-strength", who=second, json={}))
    assert second_result["early_strength_nmm2"] < first["early_strength_nmm2"]
    assert any(o["key"] == "maturity_reference_c" and o["value"] == "25" for o in second_result["overrides_used"])
    assert "maturity_reference_c" not in {d["key"] for d in second_result["defaults_used"]}
    read = world.ok(world.get(f"/api/pours/{plan['pour_id']}", who=second))
    stored = {r["result_id"]: r for r in read["formula_results"] if r["formula_key"] == "formula_3"}
    assert stored[first["result_id"]]["inputs"]["reference_c"] == "20"
    assert stored[first["result_id"]]["result"]["early_strength_nmm2"] == first["early_strength_nmm2"]
    assert stored[second_result["result_id"]]["inputs"]["reference_c"] == "25"
    assert stored[second_result["result_id"]]["supersedes_result_id"] == first["result_id"]

    # A figure put right several times counts as the last one: a newer version wins
    newer = world.ok(world.put("/api/admin/settings/limits", who=second,
                               json={"key": "maturity_reference_c", "value": 30, "source": "Site rule change rev 2",
                                     "effective_from": "2024-02-01"}))
    assert newer["version"] == 2
    third_result = world.ok(world.post(f"/api/pours/{plan['pour_id']}/early-strength", who=second, json={}))
    assert any(o["key"] == "maturity_reference_c" and o["value"] == "30" for o in third_result["overrides_used"])
    assert third_result["early_strength_nmm2"] < second_result["early_strength_nmm2"]


def test_correction_restates_early_strength_and_striking_provenance(world):
    p2 = world.project2_id
    # Special approval + striking sourced from early strength; correct a temperature reading.
    run = world.started_pour(p2, contractor="contractor", engineer="engineer", grade="C30/37")
    pour_id = run["pour_id"]
    readings = world.add_readings(pour_id, [28, 34, 31], [12, 12, 12], who="contractor")
    first_reading_id = readings["first_reading_id"]
    early = world.ok(world.post(f"/api/pours/{pour_id}/early-strength", who="contractor", json={}))
    req = world.ok(world.post(f"/api/pours/{pour_id}/striking-approval-requests", who="contractor",
                              json={"reason": "8 hour approval"}))
    approval = world.ok(world.post(f"/api/striking-approval-requests/{req['approval_request_id']}/decide",
                                   who="engineer", json={"decision": "APPROVED", "reference": "ENG-9"}))
    assessment = world.ok(world.post(f"/api/pours/{pour_id}/formwork-striking", who="contractor",
                                     json={"proposed_hours": 8, "strength_source": "early_strength",
                                           "designer_required_nmm2": 12}))
    assert assessment["strength_provenance_id"] == early["result_id"]
    assert assessment["strength_met"] is False  # 10.7 < designer 12

    corrected = world.ok(world.post(f"/api/temperature-readings/{first_reading_id}/corrections", who="contractor",
                                    json={"field_name": "temperature_c", "corrected_value": 60,
                                          "reason": "Probe was in direct sun"}))
    assert corrected["restated_early_strength_result_id"]
    assert corrected["restated_early_strength_result_id"] != early["result_id"]
    assert corrected["restated_assessments"]
    assert corrected["approval_reopened"] is True  # special approval rested on the old figure

    read = world.ok(world.get(f"/api/pours/{pour_id}", who="contractor"))
    f3 = [r for r in read["formula_results"] if r["formula_key"] == "formula_3"]
    f4 = [r for r in read["formula_results"] if r["formula_key"] == "formula_4"]
    assert len(f3) == 2 and len(f4) >= 2
    newest_f3 = [r for r in f3 if r["result_id"] == corrected["restated_early_strength_result_id"]][0]
    assert newest_f3["supersedes_result_id"] == early["result_id"]
    assert newest_f3["result"]["early_strength_nmm2"] > 10.7

    # Recorded strength at striking is restated when the pour value is corrected.
    run2 = world.started_pour(p2, contractor="contractor", engineer="engineer", grade="C30/37")
    rec_assess = world.ok(world.post(f"/api/pours/{run2['pour_id']}/formwork-striking", who="contractor",
                                     json={"proposed_hours": 24, "strength_source": "recorded_result",
                                           "strength_at_striking_nmm2": 7, "designer_required_nmm2": 5}))
    assert rec_assess["strength_met"] is True
    assert rec_assess["strength_provenance_id"]
    fixed = world.ok(world.post(f"/api/pours/{run2['pour_id']}/corrections", who="contractor",
                                json={"field_name": "recorded_strength_at_striking_nmm2", "corrected_value": 4,
                                      "reason": "Wrong test certificate entered"}))
    assert fixed["recalculated"]["restated_assessments"]

    # A planned dimension correction recalculates the planned volume, reconciliation and grade.
    run3 = world.started_pour(p2, contractor="contractor", engineer="engineer")
    world.ok(world.post(f"/api/pours/{run3['pour_id']}/finish", who="contractor",
                        json={"finished_at": world.now_iso(), "volume_poured_m3": 15.0}))
    read_before = world.ok(world.get(f"/api/pours/{run3['pour_id']}", who="contractor"))
    assert read_before["deviation_grade"] == "major" and read_before["ncr_id"]
    dim_fix = world.ok(world.post(f"/api/pours/{run3['pour_id']}/corrections", who="contractor",
                                  json={"field_name": "length_m", "corrected_value": 10,
                                        "reason": "Drawing revision B shows 10 m"}))
    assert dim_fix["new_value"] == 10
    assert dim_fix["recalculated"]["net_planned_volume_m3"] == 14.0  # 10 x 0.4 x 3.5; order with 5% is 14.7
    read_after = world.ok(world.get(f"/api/pours/{run3['pour_id']}", who="contractor"))
    assert read_after["net_planned_volume_m3"] == 14.0
    assert read_after["order_volume_m3"] == 14.7
    assert read_after["difference_m3"] == -1.0  # 14.0 planned - 15.0 poured
    assert read_after["deviation_grade"] == "minor"
    f1 = [r for r in read_after["formula_results"] if r["formula_key"] == "formula_1"]
    assert len(f1) >= 2 and any("corrected" in (r.get("label") or "").lower() for r in f1)
    # invalid correction refusals name the field
    bad_field = world.post(f"/api/pours/{run3['pour_id']}/corrections", who="contractor",
                           json={"field_name": "nope", "corrected_value": 1, "reason": "x"})
    assert bad_field.status_code == 422 and bad_field.json()["field"] == "field_name"
    missing_reason = world.post(f"/api/pours/{run3['pour_id']}/corrections", who="contractor",
                                json={"field_name": "location", "corrected_value": "L3"})
    assert missing_reason.status_code == 422 and missing_reason.json()["field"] == "reason"
