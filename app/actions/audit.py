"""Audit trail entry written through the Store audit block."""

from __future__ import annotations

from typing import Any

from app.block_inputs import BLOCK_DEFAULT_ACTIONS, interpret, interpret_exception
from app.dispatch import execute

CAPABILITY_ID = "audit"
BLOCK_IDS = ["audit"]
AUTHORED_BY = "codewhale exec"

# READS: the caller's record -> the block's declared input.
# WRITES: the caller's result only; persistence is the route's job.
# NEVER: a hardcoded block payload, a persisted row, or another block's action.


def _block_input(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "event": record.get("event") or "capability.invoked",
        "detail": record.get("detail") or record.get("title") or "",
        "resource_type": "program",
    }


def handle(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    record = dict(payload or {})
    try:
        result = execute(
            "audit",
            _block_input(record),
            action=BLOCK_DEFAULT_ACTIONS.get("audit"),
        )
    except Exception as exc:  # noqa: BLE001 - a block refusal is data, not a crash
        return _answer(interpret_exception("audit", exc))
    return _answer(interpret("audit", result))


def _answer(outcome: dict[str, Any]) -> dict[str, Any]:
    if outcome["status"] == "error":
        return {"ok": False, "error": outcome["detail"], "block": "audit"}
    if outcome["status"] == "unavailable":
        return {
            "ok": True,
            "result": {"block": "audit", "detail": outcome["detail"]},
            "blocks_unavailable": ["audit"],
        }
    return {"ok": True, "result": {"block": "audit", "block_result": outcome["result"]}}
