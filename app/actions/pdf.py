"""Document extraction through the Store PDF block."""

from __future__ import annotations

from typing import Any

from app.block_inputs import BLOCK_DEFAULT_ACTIONS, interpret, interpret_exception
from app.dispatch import execute

CAPABILITY_ID = "pdf"
BLOCK_IDS = ["pdf"]
AUTHORED_BY = "codewhale exec"

# READS: the caller's record -> the block's declared input.
# WRITES: the caller's result only; persistence is the route's job.
# NEVER: a hardcoded block payload, a persisted row, or another block's action.


def _block_input(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "file_path": record.get("document") or "material.pdf",
    }


def handle(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    record = dict(payload or {})
    try:
        result = execute(
            "pdf",
            _block_input(record),
            action=BLOCK_DEFAULT_ACTIONS.get("pdf"),
        )
    except Exception as exc:  # noqa: BLE001 - a block refusal is data, not a crash
        return _answer(interpret_exception("pdf", exc))
    return _answer(interpret("pdf", result))


def _answer(outcome: dict[str, Any]) -> dict[str, Any]:
    if outcome["status"] == "error":
        return {"ok": False, "error": outcome["detail"], "block": "pdf"}
    if outcome["status"] == "unavailable":
        return {
            "ok": True,
            "result": {"block": "pdf", "detail": outcome["detail"]},
            "blocks_unavailable": ["pdf"],
        }
    return {"ok": True, "result": {"block": "pdf", "block_result": outcome["result"]}}
