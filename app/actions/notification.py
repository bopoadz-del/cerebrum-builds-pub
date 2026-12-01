"""Notification channel health through the vendored notification block."""

from __future__ import annotations

from app import domain
from app.authority import PROCEDURES, label
from app.dispatch import block_refused, execute


AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "notification"
BLOCK_IDS = ["notification"]


def handle(payload: dict) -> dict:
    data = dict(payload or {})
    answer = execute("notification", {}, action="outbox")
    if block_refused(answer):
        return {"ok": False, "error": "notification block refused: %s" % answer.get("error")}
    result = {
        "channel": domain.text(data.get("channel"), "mcp"),
        "recipient": domain.text(data.get("recipient")),
        "message": domain.text(data.get("message")),
        "available_channels": answer.get("available_channels", []) if isinstance(answer, dict) else [],
        "status": answer.get("status") if isinstance(answer, dict) else None,
        "outbox_count": answer.get("count", 0) if isinstance(answer, dict) else 0,
    }
    return {"ok": True, "result": result, **label(PROCEDURES)}
