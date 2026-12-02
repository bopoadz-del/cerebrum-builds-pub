"""Version pin through the Store version block."""

from __future__ import annotations

from typing import Any

from app.block_inputs import BLOCK_DEFAULT_ACTIONS, interpret, interpret_exception
from app.dispatch import execute

CAPABILITY_ID = "version"
BLOCK_IDS = ["version"]
AUTHORED_BY = "codewhale exec"

# READS: the caller's record -> the block's declared input.
# WRITES: the caller's result only; persistence is the route's job.
# NEVER: a hardcoded block payload, a persisted row, or another block's action.


def _block_input(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "block_id": record.get("block_id") or "program_engine",
        "version": record.get("label") or "1.0.0",
    }


def handle(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    record = dict(payload or {})
    try:
        result = execute(
            "version",
            _block_input(record),
            action=BLOCK_DEFAULT_ACTIONS.get("version"),
        )
    except Exception as exc:  # noqa: BLE001 - a block refusal is data, not a crash
        return _answer(interpret_exception("version", exc))
    return _answer(interpret("version", result))


def _answer(outcome: dict[str, Any]) -> dict[str, Any]:
    if outcome["status"] == "error":
        return {"ok": False, "error": outcome["detail"], "block": "version"}
    if outcome["status"] == "unavailable":
        return {
            "ok": True,
            "result": {"block": "version", "detail": outcome["detail"]},
            "blocks_unavailable": ["version"],
        }
    return {"ok": True, "result": {"block": "version", "block_result": outcome["result"]}}
