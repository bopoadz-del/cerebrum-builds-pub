"""Notification: the booking events an operator or contractor is told about.

SCOPE
  READS  the request payload
  WRITES the response only (the route persists it for the caller's tenant)
  NEVER  a delivery reported as sent when the channel refused it
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from app.dispatch import execute, ok, refusal
from app.references import reference

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "notification"
ENTITY = "notification"
BLOCK_IDS = ["notification"]


def handle(payload: Optional[Dict[str, Any]] = None, repo: Any = None) -> Dict[str, Any]:
    data = dict(payload or {})
    recipient = str(data.get("recipient") or "").strip()
    message = str(data.get("message") or "").strip()
    if not recipient or not message:
        return {"ok": True, "record": dict(data), "awaiting_input": True, "sent": False}
    channel = str(data.get("channel") or "mcp")
    if channel not in ("mcp", "email", "slack", "webhook"):
        channel = "mcp"
    topic = str(data.get("topic") or "booking_update")
    sent = execute(
        "notification",
        {
            "channel": channel,
            "recipient": recipient,
            "message": message,
            "topic": topic,
            "block": "notification",
            "tool": "notification",
        },
        action="send",
    )
    if not ok(sent):
        return {"ok": False, "error": refusal(sent), "block": "notification"}
    record = {
        "recipient": recipient,
        "topic": topic,
        "message": message,
        "channel": channel,
    }
    return {"ok": True, "record": record, "sent": sent.get("sent", True),
            "delivery_ref": reference(recipient, topic, message, channel, prefix="notify")}
