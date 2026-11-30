"""Outbound email through the email block; records a local outbox item."""

from __future__ import annotations

from typing import Any, Dict

from app.actions._support import refusal, success
from app.block_inputs import default_block_action
from app.dispatch import block_failed, execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "email"
ENTITY = "email"
BLOCK_IDS = ["email"]
BLOCK_DEFAULT_ACTIONS = {"email": default_block_action("email")}


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})
    message = {
        "to": data.get("to") or "operator@example.com",
        "subject": data.get("subject") or data.get("reference") or "notice",
        "body": data.get("body") or "",
        "provider": data.get("provider") or "smtp",
    }
    answer = execute("email", message, action=BLOCK_DEFAULT_ACTIONS.get("email"))
    if block_failed(answer):
        return refusal(CAPABILITY_ID, str(answer.get("error") or "email refused"))
    unavailable = answer.get("error_kind") == "unavailable" or answer.get("status") == "unavailable"
    delivery = "queued" if unavailable else "sent"
    result = success(
        CAPABILITY_ID, data,
        to=message["to"], subject=message["subject"],
        delivery_status=delivery,
    )
    if unavailable:
        result["blocks_unavailable"] = ["email"]
        result["settings"] = ["SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASSWORD"]
    return result
