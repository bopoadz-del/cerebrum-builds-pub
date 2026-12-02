"""Program material listing through the Store OneDrive block."""

from __future__ import annotations

from typing import Any

from app.block_inputs import BLOCK_DEFAULT_ACTIONS, interpret, interpret_exception
from app.dispatch import execute

CAPABILITY_ID = "onedrive"
BLOCK_IDS = ["onedrive"]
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
            "onedrive",
            _block_input(record),
            action=BLOCK_DEFAULT_ACTIONS.get("onedrive"),
        )
    except Exception as exc:  # noqa: BLE001 - a block refusal is data, not a crash
        return _answer(interpret_exception("onedrive", exc))
    return _answer(interpret("onedrive", result))


def _answer(outcome: dict[str, Any]) -> dict[str, Any]:
    if outcome["status"] == "error":
        return {"ok": False, "error": outcome["detail"], "block": "onedrive"}
    if outcome["status"] == "unavailable":
        return {
            "ok": True,
            "result": {"block": "onedrive", "detail": outcome["detail"]},
            "blocks_unavailable": ["onedrive"],
        }
    return {"ok": True, "result": {"block": "onedrive", "block_result": outcome["result"]}}
