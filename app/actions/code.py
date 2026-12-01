"""code — analyse source through the Store code block (no execution by default)."""

from __future__ import annotations

from typing import Any, Dict

from app.actions._support import accept, refuse
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "code"
ENTITY = CAPABILITY_ID
BLOCK_IDS = ["code"]


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    payload = payload or {}
    source = str(payload.get("code") or "value = 1\n")
    language = str(payload.get("language") or "python")
    operation = str(payload.get("operation") or "analyze")
    if operation not in ("analyze", "execute"):
        operation = "analyze"
    answer = execute("code", {"code": source}, params={"language": language,
                                                       "operation": operation})
    if answer.get("status") == "error":
        return refuse(CAPABILITY_ID, str(answer.get("error")), block="code")
    return accept(CAPABILITY_ID, {
        "language": language,
        "operation": operation,
        "valid": answer.get("valid", answer.get("success")),
        "result": answer,
    })
