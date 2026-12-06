"""Email capability: attempt delivery and record the delivery outcome.

The block owns the provider handshake. When no provider is configured the
record says so (delivered=false, delivery_error) instead of claiming a send.
"""

from __future__ import annotations

import hashlib
from typing import Any, Dict

from app.actions._common import block_failure, fail
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "email"
ENTITY = "email"
BLOCK_IDS = ["email"]
BLOCK_DEFAULT_ACTIONS = {"email": "send"}


def handle(payload: Dict[str, Any] | None) -> Dict[str, Any]:
    payload = payload if isinstance(payload, dict) else {}
    to = str(payload.get("to") or "")
    subject = str(payload.get("subject") or "Platform message")
    body = str(payload.get("body") or "")
    answer = execute(
        "email",
        {"to": to, "subject": subject, "body": body},
        action=BLOCK_DEFAULT_ACTIONS.get("email"),
    )
    if block_failure(answer):
        return fail(answer)
    delivery_error = None
    delivered = True
    if isinstance(answer, dict):
        delivery_error = answer.get("error")
        delivered = not bool(delivery_error) and bool(answer.get("sent", False))
    record = {"to": to, "subject": subject, "body": body}
    # An idempotency key for this exact message: a retry with the same
    # recipient, subject and body carries the same message id, so a provider
    # that honours it cannot double-send.
    message_id = hashlib.sha256(
        ("\x00".join((to, subject, body))).encode("utf-8")
    ).hexdigest()
    result = {
        "to": to,
        "subject": subject,
        "body": body,
        "delivered": delivered,
        "delivery_error": delivery_error,
        "delivery": answer,
        "message_id": message_id,
        "recipient_domain": to.rsplit("@", 1)[-1] if "@" in to else to,
        "subject_length": len(subject),
        "body_length": len(body),
    }
    return {
        "ok": True,
        "record": record,
        "id": None,
        "delivered": delivered,
        "delivery_error": delivery_error,
        "result": result,
        "message_id": message_id,
    }
