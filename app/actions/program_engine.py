"""program_engine — Store block entry point over the content-free kernel.

The capability mirrors the block's operations: load a track.v1 document, build
a session/defense/jury prompt, export Markdown, or restore a backup. The track
is chosen by ``track_id`` against the installed packs unless the caller sends
an inline ``track_yaml`` document.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, Mapping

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
CAPABILITY_ID = "program_engine"
ENTITY = CAPABILITY_ID
BLOCK_IDS = ["program_engine"]

OPERATIONS = ("load_track", "session_prompt", "defense_prompt", "jury_prompt",
              "markdown", "restore")


def _track(payload: Mapping[str, Any]) -> Any:
    inline = payload.get("track_yaml")
    if isinstance(inline, Mapping):
        from app.cerebrum_product_kernel.programs import Track

        return Track.model_validate(dict(inline))
    wanted = str(payload.get("track_id") or "").strip()
    return (track_by_id(wanted) if wanted else None) or first_track()


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    payload = payload or {}
    operation = str(payload.get("operation") or "load_track")
    if operation not in OPERATIONS:
        return refuse(CAPABILITY_ID, f"unknown operation: {operation}")
    paths = pack_paths()
    if not paths:
        return refuse(CAPABILITY_ID, "no domain packs installed")
    try:
        track = _track(payload)
    except Exception as exc:  # noqa: BLE001 -- an invalid inline track is refused
        return refuse(CAPABILITY_ID, f"invalid track: {exc}")
    if track is None:
        return refuse(CAPABILITY_ID, "no domain pack installed")

    # The block loads and validates the pack document for every operation; the
    # kernel (the same API the block exports) assembles the answer from the
    # validated track, so one product cannot serve two prompt wordings.
    chosen = pack_for(track)
    answer = execute("program_engine", {"operation": "load_track",
                                        "path": str(chosen or paths[0])})
    if answer.get("status") == "error":
        return refuse(CAPABILITY_ID, str(answer.get("error")), block="program_engine")
    loaded = answer.get("result") or {}

    result: Dict[str, Any] = dict(requested(payload))
    result.update({"operation": operation, "track": track.id,
                   "track_name": track.name,
                   "length_weeks": track.length_weeks,
                   "validated_pack": loaded.get("id"),
                   "loaded_terms": len(loaded.get("terms") or [])})
    if chosen is not None:
        result["loaded_id"] = loaded.get("id")

    if operation == "load_track":
        result.update({"loaded_name": loaded.get("name"),
                       "version": "1.0.0"})
        return accept(CAPABILITY_ID, result)

    from app.cerebrum_product_kernel.programs import (
        State,
        backup,
        defense_prompt,
        jury_prompt,
        markdown,
        restore,
        session_prompt,
        sessions,
        term_of,
    )

    week_no = max(1, min(as_int(payload.get("week"), 1), track.length_weeks))
    if operation == "session_prompt":
        sessions_week = [s for s in sessions(date(2026, 11, 5), track.length_weeks)
                         if s.week == week_no]
        session = sessions_week[0]
        result.update({"week": week_no, "session_kind": session.kind,
                       "prompt": session_prompt(track, week_no, session)})
        return accept(CAPABILITY_ID, result)

    if operation in ("defense_prompt", "jury_prompt"):
        term = term_of(track, week_no)
        result.update({"week": week_no, "term": term.number})
        if operation == "defense_prompt":
            result["prompt"] = defense_prompt(track, term.number)
        else:
            result["prompt"] = jury_prompt(track)
        return accept(CAPABILITY_ID, result)

    if operation == "restore":
        text = payload.get("backup_text")
        if not isinstance(text, str) or not text:
            return refuse(CAPABILITY_ID, "restore needs a backup_text string")
        try:
            restored = restore(text)
        except Exception as exc:  # noqa: BLE001 -- a non-backup is refused
            return refuse(CAPABILITY_ID, f"not a backup: {exc}")
        result.update({"restored_track": restored.track, "start": restored.start,
                       "weeks_in_state": sum(len(w) for w in restored.data.values())})
        return accept(CAPABILITY_ID, result)

    state = State(track=track.id, start=str(payload.get("start_date") or "2026-11-05"),
                  data={})
    result.update({"markdown": markdown(track, state), "backup": backup(state)})
    return accept(CAPABILITY_ID, result)
