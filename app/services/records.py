"""Shared record checks, tenant-scoped reads, derived states and serializers.

Solo-actor rule: another holder of a role means an active member of this site team whose own role is that
role. An administrator acting in a role is not a second holder; a one-person team therefore acts solo.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

from fastapi import HTTPException

from .. import clock
from .. import db as dbmod
from ..errors import bad_value, conflict, missing, not_found
from ..security import Context, active_members, other_role_holders


def scoped(db: Any, site_team_id: Any) -> Any:
    return dbmod.scoped(db, site_team_id)


def team_scope(db: Any, ctx: Context) -> Any:
    return dbmod.scoped(db, ctx.site_team_id)


def _one(db: Any, ctx: Context, table: str, record_id: Any, label: str) -> dict[str, Any]:
    rows = team_scope(db, ctx).read(table, {"id": record_id}, limit=1)
    if not rows:
        raise not_found(label)
    return rows[0]


def get_pour(db: Any, ctx: Context, pour_id: Any) -> dict[str, Any]:
    return _one(db, ctx, "pours", pour_id, "pour")


def get_request(db: Any, ctx: Context, request_id: Any) -> dict[str, Any]:
    return _one(db, ctx, "inspection_requests", request_id, "inspection request")


def get_reading(db: Any, ctx: Context, reading_id: Any) -> dict[str, Any]:
    return _one(db, ctx, "temperature_readings", reading_id, "temperature reading")


def get_test(db: Any, ctx: Context, test_id: Any) -> dict[str, Any]:
    return _one(db, ctx, "cylinder_tests", test_id, "cylinder test")


def get_ncr(db: Any, ctx: Context, ncr_id: Any) -> dict[str, Any]:
    return _one(db, ctx, "non_conformances", ncr_id, "non-conformance")


def get_part(db: Any, ctx: Context, part_id: Any) -> dict[str, Any]:
    return _one(db, ctx, "formwork_parts", part_id, "formwork part")


def get_clearance(db: Any, ctx: Context, clearance_id: Any) -> dict[str, Any]:
    return _one(db, ctx, "formwork_clearances", clearance_id, "formwork clearance")


def get_removal(db: Any, ctx: Context, removal_id: Any) -> dict[str, Any]:
    return _one(db, ctx, "formwork_removals", removal_id, "formwork removal")


def get_evidence(db: Any, ctx: Context, file_id: Any) -> dict[str, Any]:
    return _one(db, ctx, "evidence_files", file_id, "evidence file")


def get_result(db: Any, ctx: Context, result_id: Any) -> dict[str, Any] | None:
    if result_id is None:
        return None
    rows = team_scope(db, ctx).read("cylinder_results", {"id": result_id}, limit=1)
    return rows[0] if rows else None


def to_int(value: Any, field: str) -> int:
    if isinstance(value, bool):
        raise bad_value(field, "a whole number is required")
    try:
        result = int(value)
    except (TypeError, ValueError):
        raise bad_value(field, "a whole number is required")
    if isinstance(value, float) and value != result:
        raise bad_value(field, "a whole number is required")
    return result


def parse_decimal(value: Any, field: str, *, allow_negative: bool = False) -> Decimal:
    if isinstance(value, bool) or value is None:
        raise bad_value(field, "a number is required")
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        raise bad_value(field, "a number is required")
    if not number.is_finite():
        raise bad_value(field, "a finite number is required")
    if not allow_negative and number < 0:
        raise bad_value(field, "must be zero or more")
    return number


def dec_str(value: Any) -> Optional[str]:
    if value is None:
        return None
    return format(value, "f") if isinstance(value, Decimal) else str(value)


def num(value: Any) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return float(value)
    return value


def check_password(password: Any, field: str = "password") -> str:
    if not isinstance(password, str) or not password:
        raise missing(field)
    if len(password) < 12:
        raise bad_value(field, "the password is too short: at least 12 characters are needed")
    if len(password) > 128:
        raise bad_value(field, "the password is too long: at most 128 characters are allowed")
    return password


# ---------- derived states ----------

def test_due_date(test: dict[str, Any]) -> date:
    return test["cast_date"] + timedelta(days=int(test["break_age_days"] or 0))


def derived_test_state(test: dict[str, Any], today: date | None = None) -> str:
    stored = test.get("state") or "cast"
    if stored in ("broken", "written_off"):
        return stored
    today = today or clock.today_site()
    return "awaited" if today >= test_due_date(test) else "cast"


def test_overdue(test: dict[str, Any], today: date | None = None) -> bool:
    today = today or clock.today_site()
    return derived_test_state(test, today) == "awaited" and today > test_due_date(test)


def pour_is_closed(pour: dict[str, Any]) -> bool:
    return pour.get("state") in ("signed_off", "called_off")


def ncr_is_open(ncr: dict[str, Any]) -> bool:
    return ncr.get("state") in ("raised", "action_agreed")


def request_overdue(request: dict[str, Any], pour: dict[str, Any], today: date | None = None) -> bool:
    """Overdue is measured from the pour's planned day in site time, not needed_at."""
    today = today or clock.today_site()
    if request.get("state") != "requested":
        return False
    planned = pour.get("planned_date")
    if isinstance(planned, str):
        planned = clock.parse_date(planned, "planned_date")
    return planned is not None and today > planned


def solo_holder_check(actor_id: str, holders: list[dict[str, Any]]) -> bool:
    """True when no other active member holds the deciding role (so this is a solo action)."""
    return len([h for h in holders if h["user_id"] != actor_id]) == 0


def other_quality_holders(db: Any, ctx: Context) -> list[dict[str, Any]]:
    return other_role_holders(db, ctx.site_team_id, "quality_engineer", ctx.user_id)


# ---------- serializers ----------

def pour_summary(db: Any, team_id: Any, pour: dict[str, Any], today: date | None = None) -> dict[str, Any]:
    today = today or clock.today_site()
    sc = dbmod.scoped(db, team_id)
    pour_id = pour["id"]
    ncrs = sc.read("non_conformances", {"pour_id": pour_id})
    open_ncr = sum(1 for n in ncrs if ncr_is_open(n))
    tests = sc.read("cylinder_tests", {"pour_id": pour_id})
    awaited = sum(1 for t in tests if derived_test_state(t, today) == "awaited")
    closed = pour_is_closed(pour)
    return {
        "pour_id": pour_id,
        "reference": pour.get("reference"),
        "area_element": pour.get("area_element"),
        "planned_date": pour.get("planned_date"),
        "mix_grade": pour.get("mix_grade"),
        "expected_volume_m3": num(pour.get("expected_volume_m3")),
        "volume_placed_m3": num(pour.get("volume_placed_m3")),
        "state": pour.get("state"),
        "closed": closed,
        "state_label": "closed" if closed else pour.get("state"),
        "open_ncr_count": open_ncr,
        "awaited_test_count": awaited,
        "open_non_conformances": [n.get("reference") for n in ncrs if ncr_is_open(n)],
        "signoff_lapsed": bool(pour.get("signoff_lapsed")),
        "created_by": pour.get("created_by"),
        "created_at": clock.iso_site(pour.get("created_at")),
    }


def reading_summary(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "reading_id": row["id"],
        "pour_id": row.get("pour_id"),
        "taken_at": clock.iso_site(row.get("taken_at")),
        "position": row.get("position"),
        "concrete_temp_c": num(row.get("concrete_temp_c")),
        "ambient_temp_c": num(row.get("ambient_temp_c")),
        "flagged": bool(row.get("flagged")),
        "judged": bool(row.get("judged")),
        "beyond_allowance": bool(row.get("beyond_allowance")),
        "state": row.get("state"),
        "recorded_by": row.get("recorded_by"),
        "recorded_at": clock.iso_site(row.get("recorded_at")),
    }


def test_summary(db: Any, team_id: Any, test: dict[str, Any], today: date | None = None,
                 pour: dict[str, Any] | None = None) -> dict[str, Any]:
    today = today or clock.today_site()
    result = None
    if test.get("result_id"):
        rows = dbmod.scoped(db, team_id).read("cylinder_results", {"id": test["result_id"]}, limit=1)
        result = rows[0] if rows else None
    if pour is None:
        rows = dbmod.scoped(db, team_id).read("pours", {"id": test.get("pour_id")}, limit=1)
        pour = rows[0] if rows else {}
    state = derived_test_state(test, today)
    overdue = test_overdue(test, today)
    closed = state in ("broken", "written_off")
    return {
        "test_id": test["id"],
        "pour_id": test.get("pour_id"),
        "pour_reference": pour.get("reference"),
        "area_element": pour.get("area_element"),
        "set_ref": test.get("set_ref"),
        "specimen_id": test.get("specimen_id"),
        "specimen_count": test.get("specimen_count"),
        "break_age_days": test.get("break_age_days"),
        "cast_date": test.get("cast_date"),
        "due_date": test_due_date(test),
        "specified_strength_mpa": num(test.get("specified_strength_mpa")),
        "diameter_mm": num(test.get("diameter_mm")),
        "state": state,
        "closed": closed,
        "closed_label": "closed" if closed else "open",
        "overdue": overdue,
        "result_id": test.get("result_id"),
        "broken_on": (result or {}).get("broken_on"),
        "load_kn": num((result or {}).get("load_kn")),
        "strength_mpa": num((result or {}).get("strength_mpa")),
        "passed": (result or {}).get("passed"),
        "crushed_by": (result or {}).get("crushed_by"),
        "failed": bool(result is not None and result.get("passed") is False),
        "written_off_reason": test.get("written_off_reason"),
        "created_at": clock.iso_site(test.get("created_at")),
    }


def request_summary(request: dict[str, Any], pour: dict[str, Any] | None = None, today: date | None = None) -> dict[str, Any]:
    today = today or clock.today_site()
    overdue = request_overdue(request, pour or {}, today)
    closed = request.get("state") in ("approved", "refused", "withdrawn")
    return {
        "request_id": request["id"],
        "pour_id": request.get("pour_id"),
        "pour_reference": (pour or {}).get("reference"),
        "area_element": request.get("area_element"),
        "needed_at": clock.iso_site(request.get("needed_at")),
        "checks_description": request.get("checks_description"),
        "state": request.get("state"),
        "closed": closed,
        "state_label": "closed" if closed else request.get("state"),
        "overdue": overdue,
        "requested_by": request.get("requested_by"),
        "requested_at": clock.iso_site(request.get("requested_at")),
        "answered_by": request.get("answered_by"),
        "answered_at": clock.iso_site(request.get("answered_at")),
        "refusal_reason": request.get("refusal_reason"),
        "withdrawn_by": request.get("withdrawn_by"),
        "withdrawn_at": clock.iso_site(request.get("withdrawn_at")),
        "withdraw_reason": request.get("withdraw_reason"),
        "solo_actor": bool(request.get("solo_actor")),
    }


def ncr_summary(ncr: dict[str, Any], pour: dict[str, Any] | None = None) -> dict[str, Any]:
    closed = ncr.get("state") in ("closed", "accepted")
    return {
        "ncr_id": ncr["id"],
        "reference": ncr.get("reference"),
        "pour_id": ncr.get("pour_id"),
        "pour_reference": (pour or {}).get("reference"),
        "area_element": (pour or {}).get("area_element"),
        "inspection_request_id": ncr.get("inspection_request_id"),
        "cylinder_test_id": ncr.get("cylinder_test_id"),
        "description": ncr.get("description"),
        "location": ncr.get("location"),
        "found_at": clock.iso_site(ncr.get("found_at")),
        "found_by": ncr.get("found_by"),
        "state": ncr.get("state"),
        "open": ncr_is_open(ncr),
        "closed": closed,
        "state_label": "closed" if closed else ncr.get("state"),
        "prior_ncr_reference": ncr.get("prior_ncr_reference"),
        "corrective_action": ncr.get("corrective_action"),
        "assigned_to_id": ncr.get("assigned_to_id"),
        "action_agreed_by": ncr.get("action_agreed_by"),
        "action_agreed_at": clock.iso_site(ncr.get("action_agreed_at")),
        "action_taken": ncr.get("action_taken"),
        "photo_evidence_id": ncr.get("photo_evidence_id"),
        "close_note": ncr.get("close_note"),
        "closed_by": ncr.get("closed_by"),
        "closed_at": clock.iso_site(ncr.get("closed_at")),
        "solo_actor": bool(ncr.get("solo_actor")),
        "acceptance_reason": ncr.get("acceptance_reason"),
        "accepted_by": ncr.get("accepted_by"),
        "accepted_at": clock.iso_site(ncr.get("accepted_at")),
        "created_at": clock.iso_site(ncr.get("created_at")),
    }


def part_summary(part: dict[str, Any], clearances: list[dict[str, Any]] | None = None,
                 removals: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    active_clearance = None
    if part.get("active_clearance_id") and clearances is not None:
        active_clearance = next((c for c in clearances if c["id"] == part["active_clearance_id"]), None)
    removal = None
    if removals:
        mine = [r for r in removals if r.get("part_id") == part["id"]]
        if mine:
            removal = sorted(mine, key=lambda r: r["id"])[-1]
    return {
        "part_id": part["id"],
        "pour_id": part.get("pour_id"),
        "part_name": part.get("part_name"),
        "state": part.get("state"),
        "active_clearance_id": part.get("active_clearance_id"),
        "removal_id": part.get("removal_id"),
        "removal_lapsed": bool((removal or {}).get("lapsed")),
        "clearance": {
            "clearance_id": active_clearance["id"],
            "evidence_type": active_clearance.get("evidence_type"),
            "cylinder_test_id": active_clearance.get("cylinder_test_id"),
            "given_by": active_clearance.get("given_by"),
            "given_at": clock.iso_site(active_clearance.get("given_at")),
            "state": active_clearance.get("state"),
        } if active_clearance else None,
        "removal": {
            "removal_id": removal["id"],
            "clearance_id": removal.get("clearance_id"),
            "removed_at": clock.iso_site(removal.get("removed_at")),
            "removed_by": removal.get("removed_by"),
            "state": removal.get("state"),
            "lapsed": bool(removal.get("lapsed")),
            "signed_off_by": removal.get("signed_off_by"),
            "signed_off_at": clock.iso_site(removal.get("signed_off_at")),
        } if removal else None,
    }


def pour_detail(db: Any, ctx: Context, pour: dict[str, Any]) -> dict[str, Any]:
    team_id = ctx.site_team_id
    sc = dbmod.scoped(db, team_id)
    today = clock.today_site()
    summary = pour_summary(db, team_id, pour, today)
    requests = sc.read("inspection_requests", {"pour_id": pour["id"]}, order="-id")
    readings = sc.read("temperature_readings", {"pour_id": pour["id"]}, order="-id")
    tests = sc.read("cylinder_tests", {"pour_id": pour["id"]}, order="id")
    ncrs = sc.read("non_conformances", {"pour_id": pour["id"]}, order="-id")
    parts = sc.read("formwork_parts", {"pour_id": pour["id"]}, order="id")
    clearances = sc.read("formwork_clearances", {"pour_id": pour["id"]}, order="id")
    removals = sc.read("formwork_removals", {"pour_id": pour["id"]}, order="id")
    return {
        **summary,
        "state": pour.get("state"),
        "closed": pour_is_closed(pour),
        "called_off_reason": pour.get("called_off_reason"),
        "called_off_by": pour.get("called_off_by"),
        "placement_started_at": clock.iso_site(pour.get("placement_started_at")),
        "placement_ended_at": clock.iso_site(pour.get("placement_ended_at")),
        "placement_method": pour.get("placement_method"),
        "docket_numbers": pour.get("docket_numbers"),
        "placement_by": pour.get("placed_by"),
        "placed_by": pour.get("placed_by"),
        "signoff_by": pour.get("signoff_by"),
        "signoff_at": clock.iso_site(pour.get("signoff_at")),
        "signoff_lapsed": bool(pour.get("signoff_lapsed")),
        "temp_min_c": num(pour.get("temp_min_c")),
        "temp_max_c": num(pour.get("temp_max_c")),
        "temp_exceed_minutes": pour.get("temp_exceed_minutes"),
        "curing_period_days": pour.get("curing_period_days"),
        "open_ncr_count": summary["open_ncr_count"],
        "awaited_test_count": summary["awaited_test_count"],
        "inspection_requests": [request_summary(r, pour, today) for r in requests],
        "temperature_readings": [reading_summary(r) for r in readings],
        "cylinder_tests": [test_summary(db, team_id, t, today, pour) for t in tests],
        "non_conformances": [ncr_summary(n, pour) for n in ncrs],
        "formwork_parts": [part_summary(p, clearances, removals) for p in parts],
    }


def next_ncr_reference(sc: Any) -> str:
    rows = sc.read("non_conformances")
    highest = 0
    for r in rows:
        ref = str(r.get("reference") or "")
        if ref.upper().startswith("NCR-"):
            try:
                highest = max(highest, int(ref.split("-", 1)[1]))
            except ValueError:
                pass
    n = highest + 1
    while sc.read("non_conformances", {"reference": f"NCR-{n:03d}"}, limit=1):
        n += 1
    return f"NCR-{n:03d}"
