"""The work queue behind product.enqueue / product.process.

A pending item is claimed once (compare-and-set on status), processed as the
tenant that enqueued it, and marked with its result. Nothing here is a no-op:
an item that cannot be claimed is reported as not pending, never re-processed.
"""

from __future__ import annotations

import json
import time
from typing import Any

from app import db

PENDING = "pending"
PROCESSING = "processing"
PROCESSED = "processed"
FAILED = "failed"

QUEUE_TABLE = "work_queue"
IDEMPOTENCY_TABLE = "idempotency"


def _marker(conn: Any) -> str:
    return "?" if db.is_sqlite(conn) else "%s"


def _decode(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    for key in ("payload", "result"):
        raw = out.get(key)
        if isinstance(raw, str) and raw:
            try:
                out[key] = json.loads(raw)
            except ValueError:
                pass
        elif raw is None:
            out[key] = None
    return out


def enqueue(
    capability_id: str,
    payload: dict[str, Any],
    *,
    idempotency_key: str | None = None,
    tenant_id: str,
) -> dict[str, Any]:
    if not tenant_id:
        raise ValueError("tenant_id is required")
    conn = db.connect()
    try:
        marker = _marker(conn)
        cursor = conn.execute(
            'INSERT INTO "%s" (tenant_id, capability_id, payload, status, idempotency_key, created_at) '
            "VALUES (%s, %s, %s, %s, %s, %s)"
            % (QUEUE_TABLE, marker, marker, marker, marker, marker, marker),
            (
                tenant_id,
                capability_id,
                json.dumps(payload, sort_keys=True, default=str),
                PENDING,
                idempotency_key,
                time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            ),
        )
        conn.commit()
        if db.is_sqlite(conn):
            item_id = int(cursor.lastrowid)
        else:  # pragma: no cover
            item_id = int(db.rows(conn, "SELECT lastval() AS id")[0]["id"])
    finally:
        conn.close()
    item = get(item_id, tenant_id=tenant_id)
    if item is None:  # pragma: no cover
        raise RuntimeError("queue item vanished after enqueue")
    return item


def get(item_id: int, *, tenant_id: str) -> dict[str, Any] | None:
    conn = db.connect()
    try:
        marker = _marker(conn)
        found = db.rows(
            conn,
            'SELECT * FROM "%s" WHERE id = %s AND tenant_id = %s' % (QUEUE_TABLE, marker, marker),
            (int(item_id), tenant_id),
        )
    finally:
        conn.close()
    return _decode(found[0]) if found else None


def claim_pending(item_id: int, *, tenant_id: str) -> dict[str, Any] | None:
    """Atomically move one pending item to processing for its tenant."""
    conn = db.connect()
    try:
        marker = _marker(conn)
        cursor = conn.execute(
            'UPDATE "%s" SET status = %s WHERE id = %s AND tenant_id = %s AND status = %s'
            % (QUEUE_TABLE, marker, marker, marker, marker),
            (PROCESSING, int(item_id), tenant_id, PENDING),
        )
        conn.commit()
        claimed = bool(cursor.rowcount)
    finally:
        conn.close()
    if not claimed:
        return None
    return get(item_id, tenant_id=tenant_id)


def mark(
    item_id: int,
    status: str,
    result: dict[str, Any] | None = None,
    *,
    from_status: str | None = None,
) -> dict[str, Any] | None:
    conn = db.connect()
    try:
        marker = _marker(conn)
        payload = json.dumps(result or {}, sort_keys=True, default=str)
        if from_status is None:
            conn.execute(
                'UPDATE "%s" SET status = %s, result = %s WHERE id = %s'
                % (QUEUE_TABLE, marker, marker, marker),
                (status, payload, int(item_id)),
            )
        else:
            conn.execute(
                'UPDATE "%s" SET status = %s, result = %s WHERE id = %s AND status = %s'
                % (QUEUE_TABLE, marker, marker, marker, marker),
                (status, payload, int(item_id), from_status),
            )
        conn.commit()
        found = db.rows(
            conn,
            'SELECT * FROM "%s" WHERE id = %s' % (QUEUE_TABLE, marker),
            (int(item_id),),
        )
    finally:
        conn.close()
    return _decode(found[0]) if found else None


def recall(key: str) -> dict[str, Any] | None:
    """The stored response for an idempotency key, if one was recorded."""
    conn = db.connect()
    try:
        marker = _marker(conn)
        found = db.rows(
            conn,
            'SELECT * FROM "%s" WHERE key = %s' % (IDEMPOTENCY_TABLE, marker),
            (str(key),),
        )
    finally:
        conn.close()
    return dict(found[0]) if found else None


def remember(key: str, entity: str, record_id: int) -> None:
    conn = db.connect()
    try:
        marker = _marker(conn)
        existing = db.rows(
            conn,
            'SELECT * FROM "%s" WHERE key = %s' % (IDEMPOTENCY_TABLE, marker),
            (str(key),),
        )
        if existing:
            conn.execute(
                'UPDATE "%s" SET entity = %s, record_id = %s WHERE key = %s'
                % (IDEMPOTENCY_TABLE, marker, marker, marker),
                (entity, int(record_id), str(key)),
            )
        else:
            conn.execute(
                'INSERT INTO "%s" (key, entity, record_id) VALUES (%s, %s, %s)'
                % (IDEMPOTENCY_TABLE, marker, marker, marker),
                (str(key), entity, int(record_id)),
            )
        conn.commit()
    finally:
        conn.close()
