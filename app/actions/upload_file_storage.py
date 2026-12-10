"""Platform-owned file storage for uploads and defect photos.

The storage block mints its own file_id; the handler carries it back into
the record so retrieve/exists/delete can find the object later.
"""

from __future__ import annotations

from typing import Any, Dict

from app.action_support import run_blocks

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "upload_file_storage"
ENTITY = "upload_file_storage"
BLOCK_IDS = ("storage",)
BLOCK_DEFAULT_ACTIONS = {"storage": "store"}

READS = ["caller.input", "file.local.read"]
WRITES = ["caller.output", "file.local.write"]
NEVER = ["file.escape_root"]


def _carry_file_id(_block_id: str, record: Dict[str, Any], answer: Any) -> None:
    if isinstance(answer, dict):
        file_id = answer.get("file_id") or (answer.get("stored") or {}).get("file_id")
        if file_id:
            record["file_id"] = str(file_id)


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    record = dict(payload or {})
    inputs = {
        "storage": {
            "content": str(record.get("content") or ""),
            "filename": str(record.get("filename") or "upload.bin"),
            "content_type": str(record.get("content_type") or "application/octet-stream"),
            "metadata": {
                "purpose": str(record.get("purpose") or "attachment"),
                "filename": str(record.get("filename") or "upload.bin"),
            },
        }
    }
    return run_blocks(
        CAPABILITY_ID, record, BLOCK_IDS, BLOCK_DEFAULT_ACTIONS,
        inputs=inputs, transform=_carry_file_id,
    )
