"""Immutable audit event entry."""

from __future__ import annotations

from typing import Any, Dict

from app.actions._support import refusal, success
from app.block_inputs import default_block_action
from app.dispatch import block_failed, execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "audit"
ENTITY = "audit"
BLOCK_IDS = ["audit"]
BLOCK_DEFAULT_ACTIONS = {"audit": default_block_action("audit")}


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})
    entry = {
        "reference": data.get("reference"),
        "event_type": data.get("event_type") or "system",
        "actor": data.get("actor") or "operator",
        "resource": data.get("resource"),
        "detail": data.get("detail"),
    }
    answer = execute("audit", entry, action=BLOCK_DEFAULT_ACTIONS.get("audit"))
    if block_failed(answer):
        return refusal(CAPABILITY_ID, str(answer.get("error") or "audit refused"))
    return success(CAPABILITY_ID, data, audit_entry=entry, immutable=True)
