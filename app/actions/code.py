"""Static analysis of program material through the Store code block."""

from __future__ import annotations

from typing import Any

from app.block_inputs import BLOCK_DEFAULT_ACTIONS, interpret, interpret_exception
from app.dispatch import execute

CAPABILITY_ID = "code"
BLOCK_IDS = ["code"]
AUTHORED_BY = "codewhale exec"

# READS: the caller's record -> the block's declared input.
# WRITES: the caller's result only; persistence is the route's job.
# NEVER: a hardcoded block payload, a persisted row, or another block's action.


def _block_input(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "code": record.get("source") or "value = 1",
        "language": record.get("language") or "python",
        "operation": "analyze",
    }


def handle(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    record = dict(payload or {})
    try:
        result = execute(
            "code",
            _block_input(record),
            action=BLOCK_DEFAULT_ACTIONS.get("code"),
            params={"operation": "analyze"},
        )
    except Exception as exc:  # noqa: BLE001 - a block refusal is data, not a crash
        return _answer(interpret_exception("code", exc))
    return _answer(interpret("code", result))


def _answer(outcome: dict[str, Any]) -> dict[str, Any]:
    if outcome["status"] == "error":
        return {"ok": False, "error": outcome["detail"], "block": "code"}
    if outcome["status"] == "unavailable":
        return {
            "ok": True,
            "result": {"block": "code", "detail": outcome["detail"]},
            "blocks_unavailable": ["code"],
        }
    return {"ok": True, "result": {"block": "code", "block_result": outcome["result"]}}
