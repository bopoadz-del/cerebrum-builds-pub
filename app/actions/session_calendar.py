"""session_calendar: the six-session week anchored to an enrolment start date.

Reads the installed pack for its length; the template, offsets, due dates and
defense placement are the kernel's rules.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from app.action_support import (
    SESSIONS_PER_WEEK,
    current_week_for,
    defense_dates,
    due_dates,
    load_packs,
    parse_start,
    pack_for,
    sessions_for,
)

CAPABILITY_ID = "session_calendar"
BLOCK_IDS: list[str] = []
AUTHORED_BY = "codewhale exec"

# CALENDAR READS: the domain pack (length_weeks, terms) + the kernel calendar.
# WRITES: the caller's result. NEVER: a hardwired calendar row.


def handle(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    body = dict(payload or {})
    track = pack_for(str(body.get("track_id") or ""), load_packs())
    start = parse_start(body.get("start_date"))
    length = int(body.get("length_weeks") or track.length_weeks)
    rows = sessions_for(track, start)[: length * SESSIONS_PER_WEEK]
    first = rows[0] if rows else None
    last = rows[-1] if rows else None
    return {
        "ok": True,
        "result": {
            "track": track.id,
            "start": start.isoformat(),
            "length_weeks": track.length_weeks,
            "sessions": len(rows),
            "sessions_per_week": SESSIONS_PER_WEEK,
            "offsets": sorted({row.offset for row in rows}),
            "first": {"date": first.date.isoformat(), "kind": first.kind} if first else None,
            "last": {"date": last.date.isoformat(), "kind": last.kind} if last else None,
            "current_week": current_week_for(start, date.today(), track.length_weeks),
            "due": due_dates(track, start),
            "defenses": defense_dates(track, start),
        },
    }
