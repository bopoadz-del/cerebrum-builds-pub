"""Education block: learner-facing text over the program material."""

from __future__ import annotations

from typing import Any

from app.block_inputs import BLOCK_DEFAULT_ACTIONS, interpret, interpret_exception
from app.dispatch import execute

CAPABILITY_ID = "education_v2"
BLOCK_IDS = ["education_v2"]
AUTHORED_BY = "codewhale exec"

# READS: the caller's record -> the block's declared input.
# WRITES: the caller's result only; persistence is the route's job.
# NEVER: a hardcoded block payload, a persisted row, or another block's action.


def _block_input(record: dict[str, Any]) -> dict[str, Any]:
    track = record.get("topic") or record.get("title") or "program"
    return {
        "text": str(track),
        "learner": record.get("learner") or "",
    }


def handle(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    record = dict(payload or {})
    try:
        result = execute(
            "education_v2",
            _block_input(record),
            action=BLOCK_DEFAULT_ACTIONS.get("education_v2"),
        )
    except Exception as exc:  # noqa: BLE001 - a block refusal is data, not a crash
        return _answer(interpret_exception("education_v2", exc))
    return _answer(interpret("education_v2", result))


def _answer(outcome: dict[str, Any]) -> dict[str, Any]:
    if outcome["status"] == "error":
        return {"ok": False, "error": outcome["detail"], "block": "education_v2"}
    if outcome["status"] == "unavailable":
        return {
            "ok": True,
            "result": {"block": "education_v2", "detail": outcome["detail"]},
            "blocks_unavailable": ["education_v2"],
        }
    return {"ok": True, "result": {"block": "education_v2", "block_result": outcome["result"]}}
