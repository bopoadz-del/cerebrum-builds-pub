"""A real work queue used by the domain-acceptance path.

Items are persisted rows; a claim changes the persisted status, and a process
claim moves pending -> processing -> processed/failed. A no-op that reports
success without changing a row is refused by the caller.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from app import store

ENTITY = "work_queue"
IDEMPOTENCY_ENTITY = "idempotency"

DEFAULT_TENANT = "local"

PENDING = "pending"
PROCESSING = "processing"
PROCESSED = "processed"
FAILED = "failed"


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def enqueue(
    capability_id: str,
    payload: Dict[str, Any],
    idempotency_key: Optional[str] = None,
    tenant_id: str = "",
) -> Dict[str, Any]:
    return store.save(
        ENTITY,
        {
            "capability_id": capability_id,
            "payload": json.dumps(payload or {}, sort_keys=True, default=str),
            "status": PENDING,
            "idempotency_key": idempotency_key or "",
            "result": "",
        },
        tenant_id=tenant_id,
    )


def get(item_id: int, tenant_id: str) -> Optional[Dict[str, Any]]:
    return store.get(ENTITY, int(item_id), tenant_id)


def claim_pending(item_id: int, tenant_id: str) -> Optional[Dict[str, Any]]:
    current = get(item_id, tenant_id)
    if not current or current.get("status") != PENDING:
        return None
    updated = store.update(ENTITY, int(item_id), {"status": PROCESSING}, tenant_id)
    if not updated or updated.get("status") != PROCESSING:
        return None
    return updated


def mark(
    item_id: int,
    status: str,
    result: Any,
    from_status: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    row = store.get(ENTITY, int(item_id), _tenant_of(item_id))
    if row is None:
        return None
    if from_status and row.get("status") != from_status:
        return row
    return store.update(
        ENTITY,
        int(item_id),
        {"status": status, "result": json.dumps(result or {}, sort_keys=True, default=str)},
        _tenant_of(item_id),
    )


def _tenant_of(item_id: int) -> str:
    conn = store.connect()
    try:
        rows = conn.execute(
            'SELECT tenant_id FROM "work_queue" WHERE id = ?', (int(item_id),)
        ).fetchall()
        return str(rows[0][0]) if rows else ""
    finally:
        conn.close()


def recall(key: str, tenant_id: str = "") -> Optional[Dict[str, Any]]:
    if not key:
        return None
    rows = store.query(
        IDEMPOTENCY_ENTITY,
        tenant_id=tenant_id or DEFAULT_TENANT,
        where="key = ?",
        params=(str(key),),
        limit=1,
    )
    return rows[0] if rows else None


def remember(key: str, entity: str, record_id: int, tenant_id: str = "") -> Dict[str, Any]:
    return store.save(
        IDEMPOTENCY_ENTITY,
        {"key": str(key), "entity": entity, "record_id": int(record_id)},
        tenant_id=tenant_id or DEFAULT_TENANT,
    )
