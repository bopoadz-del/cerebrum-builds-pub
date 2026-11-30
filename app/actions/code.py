"""Code capability — analyse or execute a snippet through the code block.

READS: the snippet, language and requested operation.
WRITES: the block's analysis or execution result.
NEVER: reports a failed execution as a success.
"""

from __future__ import annotations

from typing import Any, Dict

from app.actions._support import empty_request, block_call, block_error, refusal, success
from app.dispatch import BLOCK_DEFAULT_ACTIONS as _DEFAULT_ACTIONS

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "code"
ENTITY = CAPABILITY_ID
BLOCK_IDS = ["code"]
BLOCK_DEFAULT_ACTIONS = {"code": _DEFAULT_ACTIONS.get("code")}

OPERATIONS = ("analyze", "execute")
LANGUAGES = ("python", "javascript")


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})
    if empty_request(data):
        return success(
            {"reference": data.get("reference"), "status": data.get("status")},
            result={"processed": False, "note": "no input fields supplied"},
        )
    source = str(data.get("source_code") or "")
    if not source.strip():
        return refusal("source_code is required", field="source_code", reason="missing_required")
    operation = str(data.get("operation") or "analyze").strip().lower()
    language = str(data.get("language") or "python").strip().lower()
    if operation not in OPERATIONS:
        return refusal("operation is not declared", field="operation", allowed=list(OPERATIONS))
    if language not in LANGUAGES:
        return refusal("language is not supported", field="language", allowed=list(LANGUAGES))

    ok, result = block_call(
        "code",
        {"code": source},
        action=operation,
        params={"language": language},
    )
    if not ok:
        return refusal("code block refused the request: " + block_error(result), block="code")

    record = {
        "reference": data.get("reference"),
        "status": data.get("status"),
        "language": language,
        "operation": operation,
        "source_code": source,
    }
    return success(record, result={"operation": operation, "analysis": result})
