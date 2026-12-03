"""Client reviewer sign-off (notification block).

SCOPE
READS:  caller input; the notification block's delivery contract; the routing
        state of a certificate already issued.
WRITES: caller output only (the HTTP route persists the response record).
NEVER:  store writes from the handler, credentials in code, silent delivery
        claims -- the block's answer is reported as it is.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict

from app.actions._support import block_failed, ok, refuse, text
from app.block_inputs import BLOCK_DEFAULT_ACTIONS
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "client_reviewer_signoff"
ENTITY = "client_reviewer_signoff"
BLOCK_IDS = ["notification"]
BLOCK_DEFAULT_ACTIONS = {"notification": BLOCK_DEFAULT_ACTIONS.get("notification")}

# Routing state is not held in this process: the route supplies the stored
# sign-off row for the certificate, so a response keeps the routed_at the
# issue actually stamped even after a restart.


def _now() -> str:
    """An event time at microsecond precision: two actions never share one."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _recipient(reviewer: str) -> Dict[str, Any]:
    """A notification envelope that reaches the client reviewer.

    An email address is delivered by email; any other reviewer identity goes
    on the operator-configured webhook (queued in the declared outbox when
    no URL is set), with the reviewer named in the payload.
    """
    if "@" in reviewer:
        return {"channel": "email", "to": reviewer}
    return {"channel": "webhook"}


def handle(payload):
    payload = dict(payload or {})
    action = text(payload.get("signoff_action") or "route")
    if action not in ("route", "record_response"):
        return refuse("unknown sign-off action: %s" % action)

    certificate = text(payload.get("certificate_reference") or "certificate")
    reviewer = text(payload.get("client_reviewer") or "client-reviewer")
    decision = text(payload.get("signoff_decision") or "pending")

    routed_at = text(payload.get("routed_at"))
    responded_at = ""

    if action == "route":
        routed_at = _now()
        decision = "pending"
    else:
        responded_at = _now()

    message = "Certificate %s %s for client reviewer %s" % (
        certificate,
        "issued - sign-off requested" if action == "route" else "response recorded",
        reviewer,
    )
    block_input = {
        "message": message,
        "subject": "Certificate %s client sign-off" % certificate,
        "payload": {
            "event": "certificate_signoff_routed"
            if action == "route"
            else "certificate_signoff_recorded",
            "entity": "client_reviewer_signoff",
            "certificate_reference": certificate,
            "client_reviewer": reviewer,
            "signoff_decision": decision,
        },
    }
    block_input.update(_recipient(reviewer))
    result = execute(
        "notification",
        block_input,
        action=BLOCK_DEFAULT_ACTIONS.get("notification") or "send",
    )
    failure = block_failed(result)
    if failure and block_input.get("channel") == "email":
        # SMTP/SendGrid is an operator setting. Without it, queue the same
        # envelope on the webhook outbox rather than losing the routing.
        queued = dict(block_input)
        queued["channel"] = "webhook"
        queued.pop("to", None)
        result = execute(
            "notification",
            queued,
            action=BLOCK_DEFAULT_ACTIONS.get("notification") or "send",
        )
        failure = block_failed(result)
        if not failure:
            block_input = queued
    if failure:
        return refuse("notification block refused: %s" % failure)

    delivered = result.get("result") if isinstance(result, dict) else {}
    delivery_status = ""
    if isinstance(delivered, dict):
        delivery_status = text(delivered.get("status") or delivered.get("channel"))

    record = {
        "id": payload.get("id"),
        "certificate_reference": certificate,
        "client_reviewer": reviewer,
        "signoff_decision": decision,
        "response_note": text(payload.get("response_note")),
        "routed_at": routed_at,
        "responded_at": responded_at,
        "channel": text(block_input.get("channel") or "mcp"),
        "signoff_action": action,
        "response_state": "response_recorded"
        if action == "record_response"
        else "awaiting_client_reviewer",
        "delivery_status": delivery_status,
        "authority_label": "layer 4: procedure",
    }
    return ok(record)
