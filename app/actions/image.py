"""Image metadata through the Store image block."""

from __future__ import annotations

from typing import Any

from app.block_inputs import BLOCK_DEFAULT_ACTIONS, interpret, interpret_exception
from app.dispatch import execute

CAPABILITY_ID = "image"
BLOCK_IDS = ["image"]
AUTHORED_BY = "codewhale exec"

# READS: the caller's record -> the block's declared input.
# WRITES: the caller's result only; persistence is the route's job.
# NEVER: a hardcoded block payload, a persisted row, or another block's action.


def _block_input(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "operation": "metadata",
        "file_path": record.get("asset") or "material.png",
    }


def handle(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    record = dict(payload or {})
    try:
        result = execute(
            "image",
            _block_input(record),
            action=BLOCK_DEFAULT_ACTIONS.get("image"),
        )
    except Exception as exc:  # noqa: BLE001 - a block refusal is data, not a crash
        return _answer(interpret_exception("image", exc))
    return _answer(interpret("image", result))


def _answer(outcome: dict[str, Any]) -> dict[str, Any]:
    if outcome["status"] == "error":
        return {"ok": False, "error": outcome["detail"], "block": "image"}
    if outcome["status"] == "unavailable":
        return {
            "ok": True,
            "result": {"block": "image", "detail": outcome["detail"]},
            "blocks_unavailable": ["image"],
        }
    return {"ok": True, "result": {"block": "image", "block_result": outcome["result"]}}
