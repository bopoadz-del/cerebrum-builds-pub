"""Durable work queue over the tenant-scoped store (S12 queue outcome)."""

from __future__ import annotations

import json
from typing import Any, Dict, Optional

from app import store

PENDING = "pending"
PROCESSING = "processing"
PROCESSED = "processed"
FAILED = "failed"

ENTITY = "work_queue"
IDEMPOTENCY = "idempotency"
_SYSTEM_TENANT = "local"


def _any_tenant(record_id: int) -> Optional[Dict[str, Any]]:
    conn = store.connect()
    try:
        from app import db

        if db.backend_name() == "sqlite":
            row = conn.execute(
                'SELECT id, tenant_id, data FROM "work_queue" WHERE id = ?', (int(record_id),)
            ).fetchone()
        else:
            from sqlalchemy import text

            row = conn.execute(
                text('SELECT id, tenant_id, data FROM "work_queue" WHERE id = :id'),
                {"id": int(record_id)},
            ).fetchone()
        if row is None:
            return None
        values = tuple(row)
        data = json.loads(values[2]) if values[2] else {}
        data["id"] = values[0]
        data["tenant_id"] = values[1]
        return data
    finally:
        try:
            conn.close()
        except Exception:
            pass


def enqueue(
    capability_id: str,
    payload: Dict[str, Any],
    idempotency_key: Optional[str] = None,
    tenant_id: str = "",
) -> Dict[str, Any]:
    tenant = str(tenant_id or _SYSTEM_TENANT)
    item = {
        "capability_id": str(capability_id),
        "payload": dict(payload or {}),
        "status": PENDING,
        "idempotency_key": idempotency_key or "",
        "result": None,
    }
    saved = store.save(ENTITY, item, tenant)
    saved["status"] = PENDING
    return saved


def get(item_id: int, tenant_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    if tenant_id is None:
        return _any_tenant(int(item_id))
    return store.get(ENTITY, int(item_id), str(tenant_id))


def claim_pending(item_id: int, tenant_id: str) -> Optional[Dict[str, Any]]:
    item = store.get(ENTITY, int(item_id), str(tenant_id))
    if item is None or item.get("status") != PENDING:
        return None
    changed = dict(item)
    changed.pop("id", None)
    changed.pop("tenant_id", None)
    changed["status"] = PROCESSING
    updated = store.update(ENTITY, int(item_id), changed, str(tenant_id))
    if updated is None or updated.get("status") != PROCESSING:
        return None
    return updated


def mark(
    item_id: int,
    status: str,
    result: Any = None,
    from_status: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    item = _any_tenant(int(item_id))
    if item is None:
        return None
    if from_status is not None and item.get("status") != from_status:
        return None
    tenant = str(item.get("tenant_id") or _SYSTEM_TENANT)
    changes = {"status": str(status), "result": result}
    updated = store.update(ENTITY, int(item_id), changes, tenant)
    return updated


def recall(key: str) -> Optional[Dict[str, Any]]:
    for row in store.list_all(IDEMPOTENCY, _SYSTEM_TENANT):
        if row.get("key") == key:
            return row
    return None


def remember(key: str, entity: str, record_id: int) -> Dict[str, Any]:
    return store.save(
        IDEMPOTENCY,
        {"key": str(key), "entity": str(entity), "record_id": int(record_id)},
        _SYSTEM_TENANT,
    )
