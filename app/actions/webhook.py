"""Webhook capability: register an outbound endpoint and its event filter."""

from __future__ import annotations

import hashlib
from typing import Any, Dict
from urllib.parse import urlsplit

from app.actions._common import block_failure, fail
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "webhook"
ENTITY = "webhook"
BLOCK_IDS = ["webhook"]
BLOCK_DEFAULT_ACTIONS = {"webhook": "register"}


def handle(payload: Dict[str, Any] | None) -> Dict[str, Any]:
    payload = payload if isinstance(payload, dict) else {}
    name = str(payload.get("name") or "platform-endpoint")
    url = str(payload.get("url") or "")
    event = str(payload.get("event") or "*")
    answer = execute(
        "webhook",
        {"name": name, "url": url, "events": [event]},
        action=BLOCK_DEFAULT_ACTIONS.get("webhook"),
    )
    if block_failure(answer):
        return fail(answer)
    record = {
        "name": name,
        "url": url,
        "event": event,
        "payload": payload.get("payload") or "",
    }
    # Registration signature: a stable fingerprint of endpoint + filter +
    # sample payload, used to spot a changed registration without comparing
    # the caller's values by eye.
    signature = hashlib.sha256(
        ("\x00".join((name, url, event, str(record["payload"])))).encode("utf-8")
    ).hexdigest()
    result = dict(answer) if isinstance(answer, dict) else {"block_result": answer}
    result.update(record)
    result["signature"] = signature
    result["endpoint_host"] = urlsplit(url).netloc or url
    result["event_scope"] = event.split(".", 1)[0]
    result["payload_length"] = len(str(record["payload"]))
    return {"ok": True, "record": record, "id": None, "result": result, "signature": signature}
