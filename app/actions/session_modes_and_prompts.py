"""session_modes_and_prompts — faculty mode behaviour and prompt assembly."""

from __future__ import annotations

from datetime import date
from typing import Any, Dict

from app.actions._support import (
    accept,
    as_int,
    first_track,
    pack_for,
    pack_paths,
    refuse,
    requested,
    track_by_id,
)
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "session_modes_and_prompts"
ENTITY = CAPABILITY_ID
BLOCK_IDS = ["program_engine"]


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    payload = payload or {}
    try:
        from app.cerebrum_product_kernel.programs import (
            MODE_BY_KIND,
            MODE_TEXT,
            SessionMode,
            defense_prompt,
            jury_prompt,
            session_prompt,
            sessions,
            term_of,
        )
    except Exception as exc:  # noqa: BLE001
        return refuse(CAPABILITY_ID, f"kernel unavailable: {exc}")

    wanted = str(payload.get("track_id") or "").strip()
    track = (track_by_id(wanted) if wanted else None) or first_track()
    if track is None:
        return refuse(CAPABILITY_ID, "no domain pack installed")

    week_no = as_int(payload.get("week"), 1)
    week_no = max(1, min(week_no, track.length_weeks))
    kind = str(payload.get("session_kind") or "framework")
    rows = [s for s in sessions(date(2026, 11, 5), track.length_weeks)
            if s.week == week_no and s.kind == kind]
    session = rows[0] if rows else None
    if session is None:
        return refuse(CAPABILITY_ID, f"no {kind} session in week {week_no}")

    paths = pack_paths()
    if not paths:
        return refuse(CAPABILITY_ID, "no domain pack installed")
    chosen = pack_for(track) or paths[0]
    answer = execute("program_engine", {"operation": "load_track",
                                        "path": str(chosen)})
    if answer.get("status") == "error":
        return refuse(CAPABILITY_ID, str(answer.get("error")), block="program_engine")
    loaded = answer.get("result") or {}

    mode = MODE_BY_KIND.get(kind)
    term = term_of(track, week_no)
    result: Dict[str, Any] = dict(requested(payload))
    result.update({
        "track": track.id,
        "week": week_no,
        "weeks": track.length_weeks,
        "term": {"number": term.number, "name": term.name},
        "session": {"kind": kind, "minutes": session.minutes, "name": session.name,
                    "date": session.date.isoformat()},
        "mode": mode.value if isinstance(mode, SessionMode) else str(mode or ""),
        "mode_text": MODE_TEXT.get(mode, "") if mode is not None else "",
        "modes": [m.value for m in SessionMode],
        "prompt": session_prompt(track, week_no, session),
        "prompt_source": "app.cerebrum_product_kernel.programs.session_prompt",
        "loaded_id": loaded.get("id"),
        "defense_prompt": defense_prompt(track, term.number),
        "jury_prompt": jury_prompt(track),
    })
    return accept(CAPABILITY_ID, result)
