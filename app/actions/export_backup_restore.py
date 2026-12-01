"""export_backup_restore — Markdown export, JSON backup and guarded restore.

The caller states the operation. ``export`` renders the Markdown a learner
leaves with and a JSON backup of the enrolment state; ``restore`` accepts ONLY
a backup document and refuses anything else with :class:`RestoreError`, so a
copy-pasted page can never be mistaken for a backup and silently reset a
learner's progress.
"""

from __future__ import annotations

from typing import Any, Dict, Mapping

from app.actions._support import (
    accept,
    digest,
    first_track,
    refuse,
    requested,
    request_digest,
    track_by_id,
)
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "export_backup_restore"
ENTITY = CAPABILITY_ID
BLOCK_IDS: list[str] = []

DEFAULT_START = "2026-11-05"
OPERATIONS = ("export", "restore")


def _state_from_payload(payload: Mapping[str, Any], track_id: str) -> Any:
    from app.cerebrum_product_kernel.programs import State

    raw = payload.get("enrolment_state")
    start = str(payload.get("start_date") or DEFAULT_START)
    if isinstance(raw, str):
        try:
            import json

            raw = json.loads(raw)
        except ValueError:
            raw = None
    if isinstance(raw, Mapping):
        document = dict(raw)
        document.setdefault("track", track_id)
        document.setdefault("start", start)
        document.setdefault("data", {})
        return State.model_validate(document)
    return State(track=track_id, start=start, data={})


def _looks_like_json(text: str) -> bool:
    stripped = text.lstrip()
    return stripped.startswith("{") or stripped.startswith("[")


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    payload = payload or {}
    try:
        from app.cerebrum_product_kernel.programs import (
            RestoreError,
            backup,
            markdown,
            restore,
        )
    except Exception as exc:  # noqa: BLE001
        return refuse(CAPABILITY_ID, f"kernel unavailable: {exc}")

    wanted = str(payload.get("track_id") or "").strip()
    track = (track_by_id(wanted) if wanted else None) or first_track()
    if track is None:
        return refuse(CAPABILITY_ID, "no domain pack installed")

    declared = str(payload.get("operation") or "export").strip().lower()
    if declared not in OPERATIONS:
        declared = "export"
    backup_text = payload.get("backup_text")
    restoring = declared == "restore" or (
        isinstance(backup_text, str) and _looks_like_json(backup_text)
    )

    if restoring:
        if not isinstance(backup_text, str) or not backup_text.strip():
            return refuse(CAPABILITY_ID, "not a backup: backup_text is empty")
        try:
            state = restore(backup_text)
        except RestoreError as exc:  # anything that is not a backup is refused
            return refuse(CAPABILITY_ID, f"not a backup: {exc}")
        except Exception as exc:  # noqa: BLE001 -- malformed JSON is a refusal
            return refuse(CAPABILITY_ID, f"not a backup: {type(exc).__name__}: {exc}")
        source = "backup_text"
    else:
        try:
            state = _state_from_payload(payload, track.id)
        except Exception as exc:  # noqa: BLE001 -- a malformed state is a refusal
            return refuse(CAPABILITY_ID, f"invalid enrolment_state: {exc}")
        source = "enrolment_state"

    state_track = track_by_id(state.track) or track
    text = markdown(state_track, state)
    archived = backup(state)

    result: Dict[str, Any] = dict(requested(payload))
    result.update({
        "request_digest": request_digest(payload),
        "operation": "restore" if restoring else "export",
        "track": state_track.id,
        "restored_track": state.track,
        "start": state.start,
        "markdown": text,
        "backup": archived,
        "markdown_digest": digest(text),
        "backup_digest": digest(archived),
        "sections": text.count("## Week "),
        "weeks_in_state": sum(len(weeks) for weeks in state.data.values()),
        "restored": restoring,
        "source": source,
    })
    return accept(CAPABILITY_ID, result)
