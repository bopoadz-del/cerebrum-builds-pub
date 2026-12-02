"""program_engine: the structured-program engine as a platform capability.

The Store block validates and loads the track document (its own operation);
the capability then answers the requested engine operation from the same
kernel. Wide open to any track: the id and content come from the packs.
"""

from __future__ import annotations

from typing import Any

from app.action_support import (
    defense_dates,
    due_dates,
    load_packs,
    pack_for,
    pack_paths,
    parse_scores,
    parse_start,
    session_for,
    term_of,
)
from app.block_inputs import BLOCK_DEFAULT_ACTIONS, interpret, interpret_exception
from app.cerebrum_product_kernel.programs import (
    defense_prompt,
    jury_prompt,
    session_prompt,
    total,
    band,
)
from app.dispatch import execute

CAPABILITY_ID = "program_engine"
BLOCK_IDS = ["program_engine"]
AUTHORED_BY = "codewhale exec"

# READS: the domain pack path (validated by the block) + the kernel engine.
# WRITES: the caller's result only; persistence is the route's job.
# NEVER: a hardcoded track, week or criterion.


def _pack_path(track_id: str) -> str:
    tracks = load_packs()
    wanted = (track_id or "").strip()
    for path in pack_paths():
        name = path.stem.split(".")[0]
        if not wanted or name == wanted or (tracks and wanted == tracks[0].id):
            return str(path)
    for path in pack_paths():
        if not wanted:
            return str(path)
    raise FileNotFoundError("no domain pack is installed")


def handle(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    record = dict(payload or {})
    track = pack_for(str(record.get("track_id") or ""), load_packs())
    try:
        result = execute(
            "program_engine",
            {"operation": "load_track", "path": _pack_path(track.id)},
            action=BLOCK_DEFAULT_ACTIONS.get("program_engine"),
        )
    except Exception as exc:  # noqa: BLE001 - a block refusal is data, not a crash
        outcome = interpret_exception("program_engine", exc)
        if outcome["status"] == "error":
            return {"ok": False, "error": outcome["detail"], "block": "program_engine"}
        return {
            "ok": True,
            "result": {"block": "program_engine", "detail": outcome["detail"]},
            "blocks_unavailable": ["program_engine"],
        }
    outcome = interpret("program_engine", result)
    if outcome["status"] == "error":
        return {"ok": False, "error": outcome["detail"], "block": "program_engine"}

    operation = str(record.get("operation") or "overview")
    start = parse_start(record.get("start_date"))
    week_no = max(1, min(int(record.get("week") or 1), track.length_weeks))
    if operation == "session_prompt":
        session = session_for(str(record.get("session_kind") or "framework"), start, week_no)
        answer: dict[str, Any] = {
            "operation": operation,
            "week": week_no,
            "term": term_of(track, week_no).number,
            "session_prompt": session_prompt(track, week_no, session),
            "defense_prompt": defense_prompt(track, week_no),
            "jury_prompt": jury_prompt(track),
        }
    elif operation == "grade":
        scores = parse_scores(record.get("scores"))
        score = total(scores)
        answer = {
            "operation": operation,
            "scores": scores,
            "total": score,
            "band": band(score, track.rubric) if score is not None else None,
            "bands": dict(track.rubric.bands),
        }
    else:
        answer = {
            "operation": "overview",
            "track": {
                "id": track.id,
                "name": track.name,
                "length_weeks": track.length_weeks,
                "terms": len(track.terms),
                "weeks": sum(len(term.weeks) for term in track.terms),
            },
            "due": due_dates(track, start),
            "defenses": defense_dates(track, start),
        }
    return {"ok": True, "result": {"block": "program_engine", "engine": answer}}
