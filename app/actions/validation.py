"""Validation run through the Store validation block."""

from __future__ import annotations

from typing import Any

from app.block_inputs import BLOCK_DEFAULT_ACTIONS, interpret, interpret_exception
from app.dispatch import execute

CAPABILITY_ID = "validation"
BLOCK_IDS = ["validation"]
AUTHORED_BY = "codewhale exec"

# READS: the caller's record -> the block's declared input.
# WRITES: the caller's result only; persistence is the route's job.
# NEVER: a hardcoded block payload, a persisted row, or another block's action.


def _block_input(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": record.get("subject") or "program_engine",
        "type": "python",
        "code": record.get("content") or "value = 1",
    }


def handle(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    record = dict(payload or {})
    try:
        result = execute(
            "validation",
            _block_input(record),
            action=BLOCK_DEFAULT_ACTIONS.get("validation"),
        )
    except Exception as exc:  # noqa: BLE001 - a block refusal is data, not a crash
        return _answer(interpret_exception("validation", exc))
    return _answer(interpret("validation", result))


def _answer(outcome: dict[str, Any]) -> dict[str, Any]:
    if outcome["status"] == "error":
        return {"ok": False, "error": outcome["detail"], "block": "validation"}
    if outcome["status"] == "unavailable":
        return {
            "ok": True,
            "result": {"block": "validation", "detail": outcome["detail"]},
            "blocks_unavailable": ["validation"],
        }
    return {"ok": True, "result": {"block": "validation", "block_result": outcome["result"]}}
