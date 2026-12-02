"""Reading OCR through the Store OCR block."""

from __future__ import annotations

from typing import Any

from app.block_inputs import BLOCK_DEFAULT_ACTIONS, interpret, interpret_exception
from app.dispatch import execute

CAPABILITY_ID = "ocr"
BLOCK_IDS = ["ocr"]
AUTHORED_BY = "codewhale exec"

# READS: the caller's record -> the block's declared input.
# WRITES: the caller's result only; persistence is the route's job.
# NEVER: a hardcoded block payload, a persisted row, or another block's action.


def _block_input(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "file_path": record.get("document") or "material.png",
    }


def handle(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    record = dict(payload or {})
    try:
        result = execute(
            "ocr",
            _block_input(record),
            action=BLOCK_DEFAULT_ACTIONS.get("ocr"),
        )
    except Exception as exc:  # noqa: BLE001 - a block refusal is data, not a crash
        return _answer(interpret_exception("ocr", exc))
    return _answer(interpret("ocr", result))


def _answer(outcome: dict[str, Any]) -> dict[str, Any]:
    if outcome["status"] == "error":
        return {"ok": False, "error": outcome["detail"], "block": "ocr"}
    if outcome["status"] == "unavailable":
        return {
            "ok": True,
            "result": {"block": "ocr", "detail": outcome["detail"]},
            "blocks_unavailable": ["ocr"],
        }
    return {"ok": True, "result": {"block": "ocr", "block_result": outcome["result"]}}
