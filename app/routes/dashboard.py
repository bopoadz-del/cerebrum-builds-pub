"""Each role's own work and filtered lists, with area and day filters."""

from __future__ import annotations

from datetime import date
from typing import Any, Optional

from fastapi import APIRouter, Depends, Query

from .. import clock
from .. import db as dbmod
from ..errors import bad_value
from ..security import Context, get_context
from ..services import records

router = APIRouter()


def _in_range(day: Any, start: date | None, end: date | None) -> bool:
    if day is None:
        return start is None and end is None
    if isinstance(day, str):
        day = clock.parse_date(day, "date")
    if start and day < start:
        return False
    if end and day > end:
        return False
    return True


@router.get("/api/dashboard")
def dashboard(
    area: Optional[str] = Query(default=None),
    from_date: Optional[str] = Query(default=None),
    to_date: Optional[str] = Query(default=None),
    ctx: Context = Depends(get_context),
) -> dict[str, Any]:
    start = clock.parse_date(from_date, "from_date") if from_date else None
    end = clock.parse_date(to_date, "to_date") if to_date else None
    if start and end and end < start:
        raise bad_value("to_date", "the end date cannot be before the start date")
    db = dbmod.ensure_initialized()
    sc = dbmod.scoped(db, ctx.site_team_id)
    today = clock.today_site()
    pours_raw = sc.read("pours", order="-id")
    pour_by_id = {p["id"]: p for p in pours_raw}
    parts_raw = sc.read("formwork_parts", {"state": "cleared"}, order="id")
    clearances_raw = sc.read("formwork_clearances", order="id")
    removals_raw = sc.read("formwork_removals", order="id")

    def area_ok(pour: dict[str, Any] | None) -> bool:
        if not area:
            return True
        if not pour:
            return False
        return area.lower() in (pour.get("area_element") or "").lower()

    all_pours = [
        records.pour_summary(db, ctx.site_team_id, p, today)
        for p in pours_raw
        if area_ok(p) and _in_range(p.get("planned_date"), start, end)
    ]

    request_rows = sc.read("inspection_requests", order="-id")
    all_requests = []
    for r in request_rows:
        pour = pour_by_id.get(r.get("pour_id"))
        if not area_ok(pour):
            continue
        if not _in_range(clock.date_site(r.get("needed_at")), start, end):
            continue
        all_requests.append(records.request_summary(r, pour, today))

    test_rows = sc.read("cylinder_tests", order="id")
    all_tests = []
    for t in test_rows:
        pour = pour_by_id.get(t.get("pour_id"))
        if not area_ok(pour):
            continue
        if not _in_range(t.get("cast_date"), start, end):
            continue
        all_tests.append(records.test_summary(db, ctx.site_team_id, t, today, pour))

    ncr_rows = sc.read("non_conformances", order="-id")
    all_ncrs = []
    for n in ncr_rows:
        pour = pour_by_id.get(n.get("pour_id"))
        if not area_ok(pour):
            continue
        if not _in_range(clock.date_site(n.get("found_at")), start, end):
            continue
        all_ncrs.append(records.ncr_summary(n, pour))

    waiting_removals = []
    for part in parts_raw:
        pour = pour_by_id.get(part.get("pour_id"))
        if not area_ok(pour):
            continue
        planned = (pour or {}).get("planned_date")
        if not _in_range(planned, start, end):
            continue
        summary = records.part_summary(part, clearances_raw, removals_raw)
        summary["pour_reference"] = (pour or {}).get("reference")
        summary["area_element"] = (pour or {}).get("area_element")
        waiting_removals.append(summary)

    role = ctx.role
    if role == "inspector":
        requests = [r for r in all_requests if r["state"] == "requested"]
        pours: list[dict[str, Any]] = []
        tests: list[dict[str, Any]] = []
        ncrs: list[dict[str, Any]] = []
        removals: list[dict[str, Any]] = []
    elif role == "site_supervisor":
        pours = [p for p in all_pours if p["state"] == "placed"]
        requests = []
        tests = []
        ncrs = []
        removals = waiting_removals
    elif role == "quality_engineer":
        pours = []
        requests = [r for r in all_requests if r["overdue"]]
        tests = [t for t in all_tests if (t["state"] == "awaited" and t["overdue"]) or t.get("failed")]
        ncrs = [n for n in all_ncrs if n["open"]]
        removals = []
    elif role == "administrator":
        pours = all_pours
        requests = all_requests
        tests = [t for t in all_tests if t["state"] == "awaited" or t.get("failed")]
        ncrs = [n for n in all_ncrs if n["open"]]
        removals = waiting_removals
    else:  # site_engineer
        pours = all_pours
        requests = [r for r in all_requests if r.get("requested_by") == ctx.user_id]
        tests = [t for t in all_tests if t["state"] == "awaited"]
        ncrs = []
        removals = []

    return {
        "role": role,
        "pours": pours,
        "requests": requests,
        "tests": tests,
        "non_conformances": ncrs,
        "waiting_removals": removals,
        "counts": {
            "pours": len(pours),
            "requests": len(requests),
            "tests": len(tests),
            "non_conformances": len(ncrs),
            "waiting_removals": len(removals),
            "open_non_conformances": sum(1 for n in all_ncrs if n["open"]),
            "awaited_breaks": sum(1 for t in all_tests if t["state"] == "awaited"),
            "overdue_requests": sum(1 for r in all_requests if r["overdue"]),
        },
    }
