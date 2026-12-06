"""Notification capability: deliver through a channel, recording outbox mode.

A webhook channel with no destination configured records to the block's
outbox (nothing leaves the process) and reports that plainly. Channels that
need a credential or destination refuse instead of claiming delivery.
"""

from __future__ import annotations

from typing import Any, Dict

from app.actions._common import block_failure, fail
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "notification"
ENTITY = "notification"
BLOCK_IDS = ["notification"]
BLOCK_DEFAULT_ACTIONS = {"notification": "send"}


def handle(payload: Dict[str, Any] | None) -> Dict[str, Any]:
    payload = payload if isinstance(payload, dict) else {}
    channel = str(payload.get("channel") or "webhook").lower()
    message = str(payload.get("message") or "Platform notification")
    recipient = str(payload.get("recipient") or "")
    data: Dict[str, Any] = {"channel": channel, "message": message}
    if channel in ("email", "smtp"):
        data["to"] = recipient
        data["subject"] = "Platform notification"
        data["body"] = message
    if channel == "mcp":
        data["block"] = "audit"
        data["payload"] = {"event": "notification.delivered", "message": message}
    answer = execute(
        "notification",
        data,
        action=BLOCK_DEFAULT_ACTIONS.get("notification"),
    )
    if block_failure(answer):
        return fail(answer)
    record = {"channel": channel, "message": message, "recipient": recipient}
    return {"ok": True, "record": record, "id": None, "result": answer}
