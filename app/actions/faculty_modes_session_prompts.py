"""faculty_modes_session_prompts: session, defense and jury prompt assembly.

Every track word in a prompt comes from the pack; the mode paragraphs and the
rules of the room are faculty behaviour and live in the kernel.
"""

from __future__ import annotations

from typing import Any

from app.action_support import (
    defense_prompt,
    jury_prompt,
    load_packs,
    mode_name,
    pack_for,
    parse_start,
    session_for,
    session_prompt,
    term_of,
)
from app.action_support import pack_summary

CAPABILITY_ID = "faculty_modes_session_prompts"
BLOCK_IDS: list[str] = []
AUTHORED_BY = "codewhale exec"

# PROMPTS READS: the domain pack (track, term, week, readings, case,
#                 deliverable, rubric criteria) + kernel prompt assembly.
# WRITES: the caller's result. NEVER: a hardwired track name, theme or case.


def handle(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    body = dict(payload or {})
    track = pack_for(str(body.get("track_id") or ""), load_packs())
    start = parse_start(body.get("start_date"))
    week_no = max(1, min(int(body.get("week") or 1), track.length_weeks))
    kind = str(body.get("session_kind") or "framework")
    session = session_for(kind, start, week_no)
    term = term_of(track, week_no)
    return {
        "ok": True,
        "result": {
            "track": pack_summary(track)["name"],
            "track_id": track.id,
            "week": week_no,
            "term": term.number,
            "session": {"kind": session.kind, "name": session.name, "minutes": session.minutes},
            "mode": mode_name(session.kind),
            "session_prompt": session_prompt(track, week_no, session),
            "defense_prompt": defense_prompt(track, week_no),
            "jury_prompt": jury_prompt(track),
        },
    }
