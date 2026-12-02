"""Session reminder delivery through the Store email block."""

from __future__ import annotations

from typing import Any

from app.block_inputs import BLOCK_DEFAULT_ACTIONS, interpret, interpret_exception
from app.dispatch import execute

CAPABILITY_ID = "email"
BLOCK_IDS = ["email"]
AUTHORED_BY = "codewhale exec"

# READS: the caller's record -> the block's declared input.
# WRITES: the caller's result only; persistence is the route's job.
# NEVER: a hardcoded block payload, a persisted row, or another block's action.


def _block_input(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "to": record.get("recipient") or "guest@example.com",
        "subject": record.get("title") or "",
        "body": record.get("body") or "",
    }


def handle(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    record = dict(payload or {})
    try:
        result = execute(
            "email",
            _block_input(record),
            action=BLOCK_DEFAULT_ACTIONS.get("email"),
        )
    except Exception as exc:  # noqa: BLE001 - a block refusal is data, not a crash
        return _answer(interpret_exception("email", exc))
    return _answer(interpret("email", result))


def _answer(outcome: dict[str, Any]) -> dict[str, Any]:
    if outcome["status"] == "error":
        return {"ok": False, "error": outcome["detail"], "block": "email"}
    if outcome["status"] == "unavailable":
        return {
            "ok": True,
            "result": {"block": "email", "detail": outcome["detail"]},
            "blocks_unavailable": ["email"],
        }
    return {"ok": True, "result": {"block": "email", "block_result": outcome["result"]}}
