"""Storage capability — content-addressed object storage through the block.

READS: filename and content.
WRITES: the storage block's object store; reports the minted file id.
NEVER: accepts a store that did not return a file id.
"""

from __future__ import annotations

from typing import Any, Dict

from app.actions._support import empty_request, block_call, block_error, refusal, success
from app.dispatch import BLOCK_DEFAULT_ACTIONS as _DEFAULT_ACTIONS

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "storage"
ENTITY = CAPABILITY_ID
BLOCK_IDS = ["storage"]
BLOCK_DEFAULT_ACTIONS = {"storage": _DEFAULT_ACTIONS.get("storage")}


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})
    if empty_request(data):
        return success(
            {"reference": data.get("reference"), "status": data.get("status")},
            result={"processed": False, "note": "no input fields supplied"},
        )
    filename = str(data.get("filename") or "").strip()
    content = data.get("content")
    if not filename:
        return refusal("filename is required", field="filename", reason="missing_required")
    if content in (None, ""):
        return refusal("content is required", field="content", reason="missing_required")

    ok, stored = block_call(
        "storage",
        {"content": content, "filename": filename},
        action="store",
    )
    if not ok:
        return refusal("storage block refused the object: " + block_error(stored), block="storage")
    file_id = stored.get("file_id")
    if not file_id:
        return refusal("storage block returned no file_id", block="storage")

    record = {
        "reference": data.get("reference"),
        "status": data.get("status"),
        "filename": filename,
        "content": content,
        "file_id": file_id,
    }
    return success(record, result=stored)
