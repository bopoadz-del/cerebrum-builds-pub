"""Web source fetch through the Store web block."""

from __future__ import annotations

from typing import Any

from app.block_inputs import BLOCK_DEFAULT_ACTIONS, interpret, interpret_exception
from app.dispatch import execute

CAPABILITY_ID = "web"
BLOCK_IDS = ["web"]
AUTHORED_BY = "codewhale exec"

# READS: the caller's record -> the block's declared input.
# WRITES: the caller's result only; persistence is the route's job.
# NEVER: a hardcoded block payload, a persisted row, or another block's action.


def _block_input(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "url": record.get("url") or "https://example.com",
        "operation": "fetch",
    }


def handle(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    record = dict(payload or {})
    try:
        result = execute(
            "web",
            _block_input(record),
            action=BLOCK_DEFAULT_ACTIONS.get("web"),
        )
    except Exception as exc:  # noqa: BLE001 - a block refusal is data, not a crash
        return _answer(interpret_exception("web", exc))
    return _answer(interpret("web", result))


def _answer(outcome: dict[str, Any]) -> dict[str, Any]:
    if outcome["status"] == "error":
        return {"ok": False, "error": outcome["detail"], "block": "web"}
    if outcome["status"] == "unavailable":
        return {
            "ok": True,
            "result": {"block": "web", "detail": outcome["detail"]},
            "blocks_unavailable": ["web"],
        }
    return {"ok": True, "result": {"block": "web", "block_result": outcome["result"]}}
