"""Code: static analysis of an uploaded snippet, never remote execution.

Only the analyze operation runs locally: the service has no sandbox runner
and does not pretend to execute caller-supplied code remotely.

SCOPE
  READS  the request payload
  WRITES the response only (the route persists it for the caller's tenant)
  NEVER  executing caller code, a language it cannot parse
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from app.dispatch import execute, ok, refusal

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "code"
ENTITY = "code"
BLOCK_IDS = ["code"]


def handle(payload: Optional[Dict[str, Any]] = None, repo: Any = None) -> Dict[str, Any]:
    data = dict(payload or {})
    code = str(data.get("code") or "")
    if not code.strip():
        return {"ok": True, "record": dict(data), "awaiting_input": True, "analysis": None}
    analysed = execute(
        "code",
        {"code": code, "language": data.get("language") or "python"},
        params={"operation": "analyze"},
    )
    if not ok(analysed):
        return {"ok": False, "error": refusal(analysed), "block": "code"}
    record = {
        "code": code,
        "language": data.get("language"),
        "operation": "analyze",
        "purpose": data.get("purpose"),
    }
    return {"ok": True, "record": record, "analysis": {
        "valid": analysed.get("valid"),
        "lines": analysed.get("lines"),
        "imports": analysed.get("imports"),
        "functions": analysed.get("functions"),
        "classes": analysed.get("classes"),
        "issues": analysed.get("issues"),
    }}
