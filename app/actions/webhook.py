"""Webhook capability — registers a delivery-service event endpoint.

READS: endpoint name, target URL and the event type.
WRITES: the webhook block's endpoint registry.
NEVER: posts to a URL the SSRF guard refuses.
"""

from __future__ import annotations

from typing import Any, Dict

from app.actions._support import empty_request, block_call, block_error, refusal, success
from app.dispatch import BLOCK_DEFAULT_ACTIONS as _DEFAULT_ACTIONS

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "webhook"
ENTITY = CAPABILITY_ID
BLOCK_IDS = ["webhook"]
BLOCK_DEFAULT_ACTIONS = {"webhook": _DEFAULT_ACTIONS.get("webhook")}


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})
    if empty_request(data):
        return success(
            {"reference": data.get("reference"), "status": data.get("status")},
            result={"processed": False, "note": "no input fields supplied"},
        )
    name = str(data.get("endpoint_name") or "").strip()
    url = str(data.get("target_url") or "").strip()
    if not name:
        return refusal("endpoint_name is required", field="endpoint_name", reason="missing_required")
    if not url:
        return refusal("target_url is required", field="target_url", reason="missing_required")

    event = str(data.get("event_type") or "*").strip() or "*"
    ok, registered = block_call(
        "webhook",
        {"name": name, "url": url, "events": [event]},
        action="register",
    )
    if not ok:
        return refusal("webhook block refused the registration: " + block_error(registered), block="webhook")
    if registered.get("error"):
        return refusal("webhook block refused the registration: " + str(registered.get("error")), block="webhook")

    record = {
        "reference": data.get("reference"),
        "status": data.get("status"),
        "endpoint_name": name,
        "target_url": url,
        "event_type": event,
    }
    return success(record, result={"registered": registered.get("registered", True), "endpoint": registered})
