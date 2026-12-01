"""program_calendar — the six-session week template on real dates."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict

from app.actions._support import (
    accept,
    as_date,
    as_int,
    digest,
    first_track,
    refuse,
    requested,
    request_digest,
    track_by_id,
)
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "program_calendar"
ENTITY = CAPABILITY_ID
BLOCK_IDS: list[str] = []


def _is_iso_date(value: str) -> bool:
    try:
        date.fromisoformat(value.strip())
    except ValueError:
        return False
    return True


def _defenses(track: Any, start: date, length: int) -> list[dict]:
    from app.cerebrum_product_kernel.programs import defense_date

    if track is None:
        return []
    rows = []
    last_week = 0
    for term in track.terms:
        weeks = len(term.weeks)
        last_week = min(last_week + weeks, length)
        if last_week <= 0:
            continue
        rows.append({
            "term": term.number,
            "name": term.name,
            "last_week": last_week,
            "date": defense_date(start, last_week).isoformat(),
            "minutes": term.defense_minutes,
        })
    return rows


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    payload = payload or {}
    try:
        from app.cerebrum_product_kernel.programs import sessions, current_week, week_start
    except Exception as exc:  # noqa: BLE001
        return refuse(CAPABILITY_ID, f"kernel unavailable: {exc}")

    wanted = str(payload.get("track_id") or "").strip()
    track = (track_by_id(wanted) if wanted else None) or first_track()
    slot = track.length_weeks if track else 16
    length = as_int(payload.get("length_weeks"), slot)
    if length < 1:
        return refuse(CAPABILITY_ID, "length_weeks must be at least 1")
    raw_start = payload.get("start_date")
    start = as_date(raw_start, date(2026, 11, 5))
    start_ok = raw_start is None or (
        isinstance(raw_start, str) and _is_iso_date(raw_start)
    )
    raw_length = payload.get("length_weeks")
    length_ok = raw_length is None or str(raw_length).strip().isdigit()
    rows = sessions(start, length)
    week_one = [s for s in rows if s.week == 1]
    today = as_date(payload.get("today"), date.today())

    result: Dict[str, Any] = dict(requested(payload))
    result.update({
        "request_digest": request_digest(payload),
        "start_date_valid": start_ok,
        "length_weeks_valid": length_ok,
        "start": start.isoformat(),
        "length_weeks": length,
        "track_weeks": slot,
        "session_count": len(rows),
        "week_one": [
            {"kind": s.kind, "offset": s.offset, "minutes": s.minutes,
             "date": s.date.isoformat(), "name": s.name} for s in week_one
        ],
        "deliverable_due": (week_start(start, 1) + timedelta(days=5)).isoformat(),
        "current_week": current_week(start, today, length),
        "defenses": _defenses(track, start, length),
        "calendar_digest": digest([
            [s.week, s.kind, s.offset, s.minutes, s.date.isoformat()] for s in rows
        ]),
    })
    return accept(CAPABILITY_ID, result)
