"""Access check delegated to the Store auth block."""

from __future__ import annotations

from typing import Any

from app.block_inputs import BLOCK_DEFAULT_ACTIONS, interpret, interpret_exception
from app.dispatch import execute

CAPABILITY_ID = "auth"
BLOCK_IDS = ["auth"]
AUTHORED_BY = "codewhale exec"

# READS: the caller's record -> the block's declared input.
# WRITES: the caller's result only; persistence is the route's job.
# NEVER: a hardcoded block payload, a persisted row, or another block's action.


def _block_input(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "token": record.get("key") or "",
        "required_permission": "product.read",
        "principal": record.get("principal") or "",
    }


def handle(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    record = dict(payload or {})
    try:
        result = execute(
            "auth",
            _block_input(record),
            action=BLOCK_DEFAULT_ACTIONS.get("auth"),
        )
    except Exception as exc:  # noqa: BLE001 - a block refusal is data, not a crash
        return _answer(interpret_exception("auth", exc))
    return _answer(interpret("auth", result))


def _answer(outcome: dict[str, Any]) -> dict[str, Any]:
    if outcome["status"] == "error":
        return {"ok": False, "error": outcome["detail"], "block": "auth"}
    if outcome["status"] == "unavailable":
        return {
            "ok": True,
            "result": {"block": "auth", "detail": outcome["detail"]},
            "blocks_unavailable": ["auth"],
        }
    return {"ok": True, "result": {"block": "auth", "block_result": outcome["result"]}}
