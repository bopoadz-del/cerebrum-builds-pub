"""Audit capability: append a governed event to the hash-chained ledger."""

from __future__ import annotations

import hashlib
import json
from typing import Any, Dict

from app.actions._common import block_failure, fail
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "audit"
ENTITY = "audit"
BLOCK_IDS = ["audit"]
BLOCK_DEFAULT_ACTIONS = {"audit": "log"}


def handle(payload: Dict[str, Any] | None) -> Dict[str, Any]:
    payload = payload if isinstance(payload, dict) else {}
    event = str(payload.get("event") or "platform.record.changed")
    category = str(payload.get("category") or "system")
    resource_type = str(payload.get("resource_type") or category)
    resource_id = str(payload.get("resource_id") or "")
    details = payload.get("details") or ""
    answer = execute(
        "audit",
        {
            "event": event,
            "action_name": event,
            "category": category,
            "resource_type": resource_type,
            "resource_id": resource_id,
            "details": details if isinstance(details, dict) else {"detail": str(details)},
        },
        action=BLOCK_DEFAULT_ACTIONS.get("audit"),
    )
    if block_failure(answer):
        return fail(answer)
    record = {
        "event": event,
        "category": category,
        "resource_type": resource_type,
        "resource_id": resource_id,
        "details": details,
    }
    # The ledger's content address: a hash over the recorded event, so any
    # change to any field yields a different entry digest. The entry itself
    # carries the chain link; the digest is what the next link commits to.
    digest = hashlib.sha256(
        json.dumps(record, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()
    result = dict(answer) if isinstance(answer, dict) else {"block_result": answer}
    result.update(record)
    result["digest"] = digest
    result["severity"] = {
        "auth": "high",
        "data_access": "medium",
        "admin": "high",
        "system": "low",
    }.get(category, "info")
    result["resource"] = "%s:%s" % (resource_type, resource_id)
    result["details_recorded"] = bool(details)
    return {"ok": True, "record": record, "id": None, "result": result, "digest": digest}
