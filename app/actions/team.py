"""Cohort created through the Store team block."""

from __future__ import annotations

from typing import Any

from app.block_inputs import BLOCK_DEFAULT_ACTIONS, interpret, interpret_exception
from app.dispatch import execute

CAPABILITY_ID = "team"
BLOCK_IDS = ["team"]
AUTHORED_BY = "codewhale exec"

# READS: the caller's record -> the block's declared input.
# WRITES: the caller's result only; persistence is the route's job.
# NEVER: a hardcoded block payload, a persisted row, or another block's action.


def _block_input(record: dict[str, Any]) -> dict[str, Any]:
    name = record.get("cohort") or record.get("title") or "Cohort"
    return {
        "user_id": record.get("owner") or "director",
        "name": name,
        "slug": str(name).strip().lower().replace(" ", "-"),
    }


def handle(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    record = dict(payload or {})
    try:
        result = execute(
            "team",
            _block_input(record),
            action=BLOCK_DEFAULT_ACTIONS.get("team"),
        )
    except Exception as exc:  # noqa: BLE001 - a block refusal is data, not a crash
        return _answer(interpret_exception("team", exc))
    return _answer(interpret("team", result))


def _answer(outcome: dict[str, Any]) -> dict[str, Any]:
    if outcome["status"] == "error":
        return {"ok": False, "error": outcome["detail"], "block": "team"}
    if outcome["status"] == "unavailable":
        return {
            "ok": True,
            "result": {"block": "team", "detail": outcome["detail"]},
            "blocks_unavailable": ["team"],
        }
    return {"ok": True, "result": {"block": "team", "block_result": outcome["result"]}}
