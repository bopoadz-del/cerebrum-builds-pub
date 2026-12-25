"""Before/after evidence on the same hash chain as audit."""
from __future__ import annotations

import hashlib
from typing import Any

from app import config
from app.adapters import audit_adapter, database_adapter as db


def hash_of(blob: Any, what: str = "the payload") -> str:
    return hashlib.sha256(db.json_dumps(blob).encode("utf-8")).hexdigest()


def record_evidence(
    tenant_id: str,
    principal_id: str,
    action_execution_id: str,
    action_type: str,
    payload: Any = None,
    result: Any = None,
    when: Any = None,
) -> dict[str, Any]:
    details: dict[str, Any] = {}
    if payload is not None:
        details["payload_hash"] = hash_of(payload, "payload")
    if result is not None:
        details["result_hash"] = hash_of(result, "result")
    if not details:
        details["empty"] = True
    entry = audit_adapter.record(
        tenant_id,
        principal_id,
        action_type,
        when,
        resource_type="action_execution",
        resource_id=action_execution_id,
        details=details,
        kind="evidence",
    )
    return {"entry": entry, **details}


def verify_chain(tenant_id: str, known: dict[str, Any] | None = None) -> dict[str, Any]:
    return audit_adapter.verify(tenant_id, known)
