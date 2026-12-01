"""audit — append a content-addressed audit entry through the Store block.

The entry is addressed by the hash of what it records (message, resource,
status), so the same event always carries the same id and a different event
never reuses it: an audit trail an operator can verify, not a counter.
"""

from __future__ import annotations

from typing import Any, Dict

from app.actions._support import accept, digest, refuse, requested, request_digest
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "audit"
ENTITY = CAPABILITY_ID
BLOCK_IDS = ["audit"]


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    payload = payload or {}
    message = str(payload.get("message") or payload.get("title") or "program event")
    resource_type = str(payload.get("resource_type") or "program")
    status = str(payload.get("status") or "recorded")
    event_id = digest({"message": message, "resource_type": resource_type,
                       "status": status})
    entry = {
        "action": "log",
        "message": message,
        "resource_type": resource_type,
        "resource_id": event_id,
        "details": {"status": status, "event_id": event_id},
    }
    answer = execute("audit", entry, action="log")
    if answer.get("status") == "error":
        return refuse(CAPABILITY_ID, str(answer.get("error")), block="audit")
    result = dict(requested(payload))
    result.update({
        "request_digest": request_digest(payload),
        "event_id": event_id,
        "entry": answer.get("entry"),
        "logged": True,
        "message": message,
        "resource_type": resource_type,
        "entry_digest": digest({
            "event_id": event_id,
            "message": message,
            "resource_type": resource_type,
            "stored": answer.get("entry"),
        }),
    })
    return accept(CAPABILITY_ID, result)
