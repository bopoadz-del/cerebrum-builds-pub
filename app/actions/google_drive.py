"""Program material listing through the Store Google Drive block."""

from __future__ import annotations

from typing import Any

from app.block_inputs import BLOCK_DEFAULT_ACTIONS, interpret, interpret_exception
from app.dispatch import execute

CAPABILITY_ID = "google_drive"
BLOCK_IDS = ["google_drive"]
AUTHORED_BY = "codewhale exec"

# READS: the caller's record -> the block's declared input.
# WRITES: the caller's result only; persistence is the route's job.
# NEVER: a hardcoded block payload, a persisted row, or another block's action.


def _block_input(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "operation": "list",
        "folder": record.get("folder") or "",
    }


def handle(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    record = dict(payload or {})
    try:
        result = execute(
            "google_drive",
            _block_input(record),
            action=BLOCK_DEFAULT_ACTIONS.get("google_drive"),
        )
    except Exception as exc:  # noqa: BLE001 - a block refusal is data, not a crash
        return _answer(interpret_exception("google_drive", exc))
    return _answer(interpret("google_drive", result))


def _answer(outcome: dict[str, Any]) -> dict[str, Any]:
    if outcome["status"] == "error":
        return {"ok": False, "error": outcome["detail"], "block": "google_drive"}
    if outcome["status"] == "unavailable":
        return {
            "ok": True,
            "result": {"block": "google_drive", "detail": outcome["detail"]},
            "blocks_unavailable": ["google_drive"],
        }
    return {"ok": True, "result": {"block": "google_drive", "block_result": outcome["result"]}}
