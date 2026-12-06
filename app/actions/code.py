"""Code capability: static analysis (default) or sandboxed local execution."""

from __future__ import annotations

import os
from typing import Any, Dict

from app.actions._common import block_failure, fail
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "code"
ENTITY = "code"
BLOCK_IDS = ["code"]
BLOCK_DEFAULT_ACTIONS: Dict[str, str] = {}


def handle(payload: Dict[str, Any] | None) -> Dict[str, Any]:
    payload = payload if isinstance(payload, dict) else {}
    source = str(payload.get("source") or "")
    language = str(payload.get("language") or "python")
    operation = str(payload.get("operation") or "analyze")
    if operation == "execute" and os.getenv("PLATFORM_CODE_EXECUTION", "").strip().lower() not in ("1", "true", "yes"):
        return {
            "ok": False,
            "error": "code execution is disabled; set PLATFORM_CODE_EXECUTION=1 to enable it",
            "error_kind": "unavailable",
        }
    answer = execute(
        "code",
        {"code": source or "pass", "language": language},
        action=BLOCK_DEFAULT_ACTIONS.get("code"),
        operation=operation,
    )
    if block_failure(answer):
        return fail(answer)
    record = {"source": source, "language": language, "operation": operation}
    return {"ok": True, "record": record, "id": None, "result": answer}
