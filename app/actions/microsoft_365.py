"""Workspace status through the Store Microsoft 365 block."""

from __future__ import annotations

from typing import Any

from app.block_inputs import BLOCK_DEFAULT_ACTIONS, interpret, interpret_exception
from app.dispatch import execute

CAPABILITY_ID = "microsoft_365"
BLOCK_IDS = ["microsoft_365"]
AUTHORED_BY = "codewhale exec"

# READS: the caller's record -> the block's declared input.
# WRITES: the caller's result only; persistence is the route's job.
# NEVER: a hardcoded block payload, a persisted row, or another block's action.


def _block_input(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "connection": record.get("connection") or "default",
    }


def handle(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    record = dict(payload or {})
    try:
        result = execute(
            "microsoft_365",
            _block_input(record),
            action=BLOCK_DEFAULT_ACTIONS.get("microsoft_365"),
        )
    except Exception as exc:  # noqa: BLE001 - a block refusal is data, not a crash
        return _answer(interpret_exception("microsoft_365", exc))
    return _answer(interpret("microsoft_365", result))


def _answer(outcome: dict[str, Any]) -> dict[str, Any]:
    if outcome["status"] == "error":
        return {"ok": False, "error": outcome["detail"], "block": "microsoft_365"}
    if outcome["status"] == "unavailable":
        return {
            "ok": True,
            "result": {"block": "microsoft_365", "detail": outcome["detail"]},
            "blocks_unavailable": ["microsoft_365"],
        }
    return {"ok": True, "result": {"block": "microsoft_365", "block_result": outcome["result"]}}
