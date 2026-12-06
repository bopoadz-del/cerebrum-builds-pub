"""Auth capability: validate a presented API key through the auth block."""

from __future__ import annotations

import hashlib
from typing import Any, Dict

from app.actions._common import block_failure, fail
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "auth"
ENTITY = "auth"
BLOCK_IDS = ["auth"]
BLOCK_DEFAULT_ACTIONS = {"auth": "validate"}


def handle(payload: Dict[str, Any] | None) -> Dict[str, Any]:
    payload = payload if isinstance(payload, dict) else {}
    api_key = str(payload.get("api_key") or "")
    answer = execute(
        "auth",
        {"api_key": api_key, "block": str(payload.get("principal") or "")},
        action=BLOCK_DEFAULT_ACTIONS.get("auth"),
    )
    if block_failure(answer):
        return fail(answer)
    fingerprint = hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:16] if api_key else ""
    record = {
        "principal": payload.get("principal") or "",
        "owner": payload.get("owner") or "",
        "key_fingerprint": fingerprint,
    }
    return {"ok": True, "record": record, "id": None, "result": answer}
