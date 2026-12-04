"""A real work queue: enqueue, claim, process, mark.

The queue is a table, not a list in memory, and a claim is a conditional
update (pending -> processing) so two workers cannot process the same item.
An idempotency key remembers the record a create produced, so a repeated
create returns the same row instead of forking it.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Optional

from app import store

PENDING = "pending"
PROCESSING = "processing"
PROCESSED = "processed"
FAILED = "failed"

DEFAULT_TENANT = store.DEFAULT_TENANT


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def enqueue(
    capability_id: str,
    payload: Dict[str, Any],
    idempotency_key: Optional[str] = None,
    tenant_id: Optional[str] = None,
) -> Dict[str, Any]:
    tenant = str(tenant_id or DEFAULT_TENANT)
    if idempotency_key:
        existing = recall(str(idempotency_key), tenant)
        if existing:
            row = get(existing["record_id"], tenant)
            if row is not None:
                return row
    return store.save(
        "work_queue",
        {
            "capability_id": capability_id,
            "payload": dict(payload or {}),
            "status": PENDING,
            "result": None,
            "idempotency_key": idempotency_key,
            "created_at": _now(),
            "updated_at": _now(),
        },
        tenant_id=tenant,
    )


def get(item_id: Any, tenant_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    if item_id in (None, ""):
        return None
    return store.get("work_queue", item_id, tenant_id=tenant_id)


def claim_pending(item_id: Any, tenant_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    return store.update_if(
        "work_queue",
        item_id,
        {"status": PROCESSING, "updated_at": _now()},
        require={"status": PENDING},
        tenant_id=tenant_id,
    )


def mark(
    item_id: Any,
    status: str,
    result: Optional[Dict[str, Any]] = None,
    from_status: Optional[str] = None,
    tenant_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    return store.update_if(
        "work_queue",
        item_id,
        {"status": status, "result": result or {}, "updated_at": _now()},
        require={"status": from_status} if from_status else None,
        tenant_id=tenant_id,
    )


def recall(key: str, tenant_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    rows = store.query("idempotency", {"key": str(key)}, tenant_id=tenant_id, limit=1)
    return rows[0] if rows else None


def remember(key: str, entity: str, record_id: Any, tenant_id: Optional[str] = None) -> Dict[str, Any]:
    existing = recall(key, tenant_id)
    if existing:
        return existing
    return store.save(
        "idempotency",
        {"key": str(key), "entity": entity, "record_id": record_id, "created_at": _now()},
        tenant_id=tenant_id,
    )
