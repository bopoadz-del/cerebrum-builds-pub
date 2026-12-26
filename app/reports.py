"""Registers and summaries read from the product's own records, strictly within the signed-in customer."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Optional

from .clock import now_utc, parse_iso, today_iso
from .errors import unprocessable
from .store import store

REGISTERS = ["pours_awaiting_inspection", "inspection_requests_by_age", "tests_due_28d", "striking_due",
             "open_nonconformances", "strength_not_accepted", "volume_deviations", "recurring_defects"]


def visible_project_ids(identity: Any) -> list[str]:
    from .rbac import is_admin
    st = store()
    projects = st.read("projects", {"customer_id": identity.customer_id})
    if is_admin(identity):
        return [p["id"] for p in projects]
    roles = st.read("project_roles", {"customer_id": identity.customer_id, "user_id": identity.user_id})
    allowed = {r["project_id"] for r in roles}
    return [p["id"] for p in projects if p["id"] in allowed]


def _rows(identity: Any, table: str, project_id: Optional[str] = None) -> list[dict[str, Any]]:
    st = store()
    where: dict[str, Any] = {"customer_id": identity.customer_id}
    if project_id:
        where["project_id"] = project_id
    rows = st.read(table, where)
    allowed = set(visible_project_ids(identity))
    return [r for r in rows if not r.get("project_id") or r.get("project_id") in allowed]


def _current_result(ir_id: str) -> Optional[dict[str, Any]]:
    ir = store().get("inspection_requests", ir_id)
    if not ir or not ir.get("current_result_id"):
        return None
    return store().get("inspection_results", ir["current_result_id"])


def _dec(value: Any) -> Decimal:
    try:
        return Decimal(str(value))
    except Exception:
        return Decimal(0)


def register_rows(identity: Any, register: str, project_id: Optional[str] = None, limit: int = 50) -> dict[str, Any]:
    if register not in REGISTERS:
        raise unprocessable(f"register must be one of: {', '.join(REGISTERS)}", "register")
    from .rbac import require_project_access, is_admin
    if project_id:
        require_project_access(identity, project_id)
    elif not is_admin(identity) and not visible_project_ids(identity):
        return {"register": register, "rows": [], "totals": {"count": 0}, "count": 0, "generated_at": now_utc().isoformat()}
    limit = max(1, min(int(limit or 50), 1000))
    st = store()
    rows: list[dict[str, Any]] = []
    totals: dict[str, Any] = {}
    if register == "pours_awaiting_inspection":
        pours = _rows(identity, "pours", project_id)
        irs = _rows(identity, "inspection_requests", project_id)
        by_pour: dict[str, list[dict[str, Any]]] = {}
        for ir in irs:
            by_pour.setdefault(ir["pour_id"], []).append(ir)
        for p in pours:
            if p.get("status") == "closed":
                continue
            accepted = any((_current_result(ir["id"]) or {}).get("result") == "ACCEPTED" for ir in by_pour.get(p["id"], []))
            if accepted:
                continue
            rows.append({
                "pour_id": p["id"], "project_id": p.get("project_id"), "element_name": p.get("element_name"),
                "location": p.get("location"), "status": p.get("status"), "hold_reason": p.get("hold_reason"),
                "net_planned_volume_m3": p.get("net_planned_volume_m3"), "ir_numbers": [ir["ir_number"] for ir in by_pour.get(p["id"], [])],
                "created_at": p.get("created_at"),
            })
        rows.sort(key=lambda r: r.get("created_at") or "")
    elif register == "inspection_requests_by_age":
        now = now_utc()
        for ir in _rows(identity, "inspection_requests", project_id):
            created = parse_iso(ir.get("created_at"), "created_at")
            age_hours = (now - created).total_seconds() / 3600.0
            res = _current_result(ir["id"])
            rows.append({
                "ir_id": ir["id"], "ir_number": ir.get("ir_number"), "pour_id": ir.get("pour_id"),
                "project_id": ir.get("project_id"), "status": ir.get("status"),
                "result": (res or {}).get("result"), "notice_hours": ir.get("notice_hours"),
                "required_notice_hours": ir.get("required_notice_hours"), "created_at": ir.get("created_at"),
                "age_hours": round(age_hours, 2), "age_days": round(age_hours / 24.0, 2),
            })
        rows.sort(key=lambda r: -r["age_hours"])
    elif register == "tests_due_28d":
        from .calculations.limits import resolve_settings, value_of
        tests = [t for t in _rows(identity, "cylinder_tests", project_id) if not t.get("is_superseded")]
        projects = {p["id"]: p for p in st.read("projects", {"customer_id": identity.customer_id})}
        today = date.fromisoformat(today_iso())
        for t in tests:
            tz = (projects.get(t.get("project_id")) or {}).get("timezone")
            resolved = resolve_settings(identity.customer_id, t.get("project_id"))
            due_days = int(value_of(resolved, "acceptance_age_days"))
            try:
                sampling = date.fromisoformat(str(t.get("sampling_date"))[:10])
            except Exception:
                sampling = date.fromisoformat(today_iso(tz))
            due = sampling + timedelta(days=due_days)
            rows.append({
                "test_id": t["id"], "pour_id": t.get("pour_id"), "project_id": t.get("project_id"),
                "grade": t.get("grade"), "sampling_date": t.get("sampling_date"), "age_days": t.get("age_days"),
                "due_date": due.isoformat(), "due_age_days": due_days,
                "days_remaining": (due - today).days, "average_strength_nmm2": t.get("average_strength_nmm2"),
                "acceptance_status": _latest_acceptance_status(t.get("pour_id")),
            })
        rows.sort(key=lambda r: r["due_date"])
    elif register == "striking_due":
        assessments = _rows(identity, "striking_assessments", project_id)
        latest_by_pour: dict[str, dict[str, Any]] = {}
        for a in sorted(assessments, key=lambda x: (x.get("created_at") or "", x["id"])):
            if a.get("status") in ("active", "reopened") or a["id"] not in latest_by_pour:
                latest_by_pour[a["pour_id"]] = a
        now = now_utc()
        for pid, a in latest_by_pour.items():
            pour = st.get("pours", pid)
            if not pour or pour.get("status") == "closed":
                continue
            if not pour.get("finished_at"):
                continue
            try:
                finished = parse_iso(pour["finished_at"], "finished_at")
                due_at = finished + timedelta(hours=float(a.get("h_hours") or 0))
            except Exception:
                continue
            if due_at <= now:
                rows.append({
                    "assessment_id": a["id"], "pour_id": pid, "project_id": pour.get("project_id"),
                    "h_hours": a.get("h_hours"), "finished_at": pour.get("finished_at"),
                    "due_at": due_at.isoformat(), "due": True, "strength_met": bool(a.get("strength_met")),
                    "answer": a.get("answer"), "status": a.get("status"),
                })
        rows.sort(key=lambda r: r["due_at"])
    elif register == "open_nonconformances":
        today = date.fromisoformat(today_iso())
        for n in _rows(identity, "nonconformances", project_id):
            if n.get("status") == "CLOSED":
                continue
            try:
                created_day = date.fromisoformat(str(n.get("created_at"))[:10])
                age = (today - created_day).days
            except Exception:
                age = 0
            rows.append({
                "ncr_id": n["id"], "ncr_number": n.get("ncr_number"), "pour_id": n.get("pour_id"),
                "project_id": n.get("project_id"), "status": n.get("status"), "severity": n.get("severity"),
                "disposition": n.get("disposition"), "age_days": age, "created_at": n.get("created_at"),
                "recurrence_risk_id": n.get("recurrence_risk_id"),
            })
        rows.sort(key=lambda r: (-r["age_days"], r["ncr_number"] or ""))
        totals["by_status"] = {}
        for r in rows:
            totals["by_status"][r["status"]] = totals["by_status"].get(r["status"], 0) + 1
    elif register == "strength_not_accepted":
        acceptances = _rows(identity, "strength_acceptances", project_id)
        latest: dict[str, dict[str, Any]] = {}
        for a in sorted(acceptances, key=lambda x: (x.get("created_at") or "", x["id"])):
            latest[a["pour_id"]] = a
        for pid, a in latest.items():
            if a.get("status") != "not accepted":
                continue
            try:
                failing = json.loads(a.get("failing_test_ids_json") or "[]")
            except Exception:
                failing = []
            rows.append({
                "acceptance_id": a["id"], "pour_id": pid, "project_id": a.get("project_id"),
                "grade": a.get("grade"), "status": a.get("status"), "rolling_average": a.get("rolling_average"),
                "failing_test_ids": failing, "ncr_id": a.get("ncr_id"), "created_at": a.get("created_at"),
            })
        rows.sort(key=lambda r: r.get("created_at") or "")
    elif register == "volume_deviations":
        recs = _rows(identity, "reconciliations", project_id)
        latest: dict[str, dict[str, Any]] = {}
        for r in sorted(recs, key=lambda x: (x.get("created_at") or "", x["id"])):
            latest[r["pour_id"]] = r
        total_diff = Decimal(0)
        for pid, r in latest.items():
            if r.get("deviation_grade") in (None, "no deviation"):
                continue
            total_diff += _dec(r.get("difference_m3"))
            rows.append({
                "reconciliation_id": r["id"], "pour_id": pid, "project_id": r.get("project_id"),
                "planned_volume_m3": r.get("planned_volume_m3"), "volume_poured_m3": r.get("volume_poured_m3"),
                "difference_m3": r.get("difference_m3"), "difference_percent": r.get("difference_percent"),
                "deviation_grade": r.get("deviation_grade"), "ncr_id": r.get("ncr_id"),
                "created_at": r.get("created_at"),
            })
        totals["difference_m3_total"] = str(total_diff)
        rows.sort(key=lambda r: r.get("created_at") or "")
    elif register == "recurring_defects":
        from .recurrence import risk_view
        for risk in st.read("recurrence_risks", {"customer_id": identity.customer_id}, order="updated_at"):
            if int(risk.get("occurrence_count") or 0) < 2:
                continue
            if project_id:
                linked = set(json.loads(risk.get("ncr_ids_json") or "[]"))
                ncrs = [st.get("nonconformances", nid) for nid in linked]
                if not any(n and n.get("project_id") == project_id for n in ncrs):
                    continue
            rows.append(risk_view(risk))
        rows.sort(key=lambda r: -int(r.get("occurrence_count") or 0))
    totals["count"] = len(rows)
    sliced = rows[:limit]
    return {"register": register, "rows": sliced, "totals": totals, "count": len(rows),
            "generated_at": now_utc().isoformat()}


def _latest_acceptance_status(pour_id: Optional[str]) -> Optional[str]:
    if not pour_id:
        return None
    rows = store().read("strength_acceptances", {"pour_id": pour_id}, order="created_at")
    return rows[-1]["status"] if rows else None


def summary(identity: Any) -> dict[str, Any]:
    counts: dict[str, Any] = {}
    for reg in ("pours_awaiting_inspection", "open_nonconformances", "tests_due_28d", "striking_due", "recurring_defects"):
        try:
            counts[reg] = register_rows(identity, reg, None, 1000)["count"]
        except Exception:
            counts[reg] = 0
    try:
        holds = sum(1 for p in _rows(identity, "pours") if p.get("hold_reason") or p.get("over_temperature_hold"))
        counts["holds"] = holds
    except Exception:
        counts["holds"] = 0
    return counts
