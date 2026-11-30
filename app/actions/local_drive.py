"""Local Drive capability — sandboxed file access under the drive root.

READS: the requested operation, file name and content.
WRITES: the local_drive block (list / write / read), confined to its root.
NEVER: follows a path that escapes the configured root.
"""

from __future__ import annotations

from typing import Any, Dict

from app.actions._support import empty_request, block_call, block_error, refusal, success
from app.dispatch import BLOCK_DEFAULT_ACTIONS as _DEFAULT_ACTIONS

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "local_drive"
ENTITY = CAPABILITY_ID
BLOCK_IDS = ["local_drive"]
BLOCK_DEFAULT_ACTIONS = {"local_drive": _DEFAULT_ACTIONS.get("local_drive")}

OPERATIONS = ("list", "write", "read")


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})
    if empty_request(data):
        return success(
            {"reference": data.get("reference"), "status": data.get("status")},
            result={"processed": False, "note": "no input fields supplied"},
        )
    operation = str(data.get("operation") or "list").strip().lower()
    if operation not in OPERATIONS:
        return refusal("operation is not declared", field="operation", allowed=list(OPERATIONS))
    file_name = str(data.get("file_name") or "").strip()

    params: Dict[str, Any] = {"folder_path": "."}
    block_payload: Dict[str, Any] = {}
    if operation in ("write", "read"):
        if not file_name:
            return refusal("file_name is required for %s" % operation, field="file_name", reason="missing_required")
        if ".." in file_name.split("/") or file_name.startswith("/"):
            return refusal("file_name must stay inside the drive root", field="file_name", reason="path_escape")
        params["file_path"] = file_name
    if operation == "write":
        params["content"] = str(data.get("content") or "")

    ok, result = block_call("local_drive", block_payload, action=operation, params=params)
    if not ok:
        return refusal("local drive refused the operation: " + block_error(result), block="local_drive")

    record = {
        "reference": data.get("reference"),
        "status": data.get("status"),
        "file_name": file_name,
        "content": data.get("content"),
        "operation": operation,
    }
    return success(
        record,
        result={
            "operation": operation,
            "file_path": result.get("file_path"),
            "files": result.get("files"),
            "total": result.get("total"),
        },
    )
