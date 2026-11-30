"""Principal validation and role decision."""

from __future__ import annotations

from typing import Any, Dict

from app.actions._support import refusal, success
from app.block_inputs import default_block_action
from app.dispatch import block_failed, execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "auth"
ENTITY = "auth"
BLOCK_IDS = ["auth"]
BLOCK_DEFAULT_ACTIONS = {"auth": default_block_action("auth")}


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})
    token_ref = str(data.get("token_ref") or data.get("reference") or "anonymous")
    answer = execute("auth", {"action": "validate", "token": token_ref},
                     action=BLOCK_DEFAULT_ACTIONS.get("auth"))
    if block_failed(answer):
        return refusal(CAPABILITY_ID, str(answer.get("error") or "auth refused"))
    inner = answer.get("result") if isinstance(answer.get("result"), dict) else answer
    valid = bool(inner.get("valid")) if isinstance(inner, dict) else False
    requested = data.get("decision")
    decision = requested if requested in ("allow", "deny") else ("allow" if valid else "deny")
    return success(
        CAPABILITY_ID, data,
        principal=data.get("principal") or "operator",
        role=data.get("role") or "readonly",
        decision=decision,
        token_valid=valid,
    )
