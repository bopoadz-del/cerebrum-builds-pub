"""Durable queue + idempotency ledger used by the domain outcomes.

The ``work_queue`` table is created by alembic revision 0003_work_queue;
nothing here issues CREATE TABLE. Every row carries the tenant that
enqueued it, and processing claims a row atomically so two workers can
never process the same item twice.
"""

from __future__ import annotations

import datetime as _dt
import json

from app import store

PENDING = "pending"
PROCESSING = "processing"
PROCESSED = "processed"
FAILED = "failed"


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat()


def _conn():
    return store.connect()


def _row_to_item(row) -> dict | None:
    if row is None:
        return None
    item = dict(row) if not hasattr(row, "_mapping") else dict(row._mapping)
    for key in ("payload", "result"):
        raw = item.get(key)
        if isinstance(raw, str):
            try:
                item[key] = json.loads(raw)
            except ValueError:
                item[key] = raw
    if item.get("id") is not None:
        item["id"] = int(item["id"])
    return item


def _select(conn, item_id):
    return conn.execute(
        "SELECT id, idempotency_key, capability_id, entity, record_id, tenant_id, "
        "status, payload, result, created_at, updated_at FROM work_queue WHERE id = ?",
        (int(item_id),),
    ).fetchone()


def enqueue(capability_id: str, payload: dict, idempotency_key=None,
            tenant_id: str = "local") -> dict:
    """Persist a pending item and return it.

    A repeated ``idempotency_key`` returns the item that key already
    created instead of duplicating the work.
    """
    conn = _conn()
    try:
        if idempotency_key:
            existing = conn.execute(
                "SELECT id FROM work_queue WHERE idempotency_key = ?",
                (str(idempotency_key),),
            ).fetchone()
            if existing is not None:
                return _row_to_item(_select(conn, existing[0]))
        now = _now()
        cursor = conn.execute(
            "INSERT INTO work_queue "
            "(idempotency_key, capability_id, entity, record_id, tenant_id, status, "
            " payload, result, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                str(idempotency_key) if idempotency_key else None,
                str(capability_id),
                str(capability_id),
                None,
                str(tenant_id),
                PENDING,
                json.dumps(payload or {}, default=str),
                None,
                now,
                now,
            ),
        )
        conn.commit()
        return _row_to_item(_select(conn, cursor.lastrowid))
    finally:
        conn.close()


def get(item_id, tenant_id=None) -> dict | None:
    conn = _conn()
    try:
        row = _select(conn, item_id)
    finally:
        conn.close()
    item = _row_to_item(row)
    if item is None:
        return None
    if tenant_id is not None and str(item.get("tenant_id")) != str(tenant_id):
        return None
    return item


def claim_pending(item_id, tenant_id: str | None = None) -> dict | None:
    """Atomically move one pending item to processing.

    Returns the claimed item, or None when the item is absent, belongs to
    another tenant, or is no longer pending.
    """
    conn = _conn()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = _select(conn, item_id)
        item = _row_to_item(row)
        if item is None or item.get("status") != PENDING:
            conn.rollback()
            return None
        if tenant_id is not None and str(item.get("tenant_id")) != str(tenant_id):
            conn.rollback()
            return None
        conn.execute(
            "UPDATE work_queue SET status = ?, updated_at = ? WHERE id = ? AND status = ?",
            (PROCESSING, _now(), int(item_id), PENDING),
        )
        conn.commit()
        return _row_to_item(_select(conn, item_id))
    finally:
        conn.close()


def mark(item_id, status: str, result=None, from_status: str | None = None) -> dict | None:
    """Record the terminal status and result of a claimed item."""
    conn = _conn()
    try:
        if from_status is None:
            conn.execute(
                "UPDATE work_queue SET status = ?, result = ?, updated_at = ? WHERE id = ?",
                (str(status), json.dumps(result, default=str), _now(), int(item_id)),
            )
        else:
            conn.execute(
                "UPDATE work_queue SET status = ?, result = ?, updated_at = ? "
                "WHERE id = ? AND status = ?",
                (str(status), json.dumps(result, default=str), _now(),
                 int(item_id), str(from_status)),
            )
        conn.commit()
        return _row_to_item(_select(conn, item_id))
    finally:
        conn.close()


def remember(key: str, entity: str, record_id) -> None:
    """Record an idempotency key against the record it produced."""
    conn = _conn()
    try:
        now = _now()
        conn.execute(
            "INSERT INTO work_queue "
            "(idempotency_key, capability_id, entity, record_id, tenant_id, status, "
            " payload, result, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(idempotency_key) DO UPDATE SET "
            "entity = excluded.entity, record_id = excluded.record_id, "
            "status = excluded.status, updated_at = excluded.updated_at",
            (
                str(key),
                str(entity),
                str(entity),
                str(record_id),
                "local",
                PROCESSED,
                "{}",
                None,
                now,
                now,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def recall(key: str) -> dict | None:
    """Return the record an idempotency key already produced, if any."""
    conn = _conn()
    try:
        row = conn.execute(
            "SELECT entity, record_id, status FROM work_queue WHERE idempotency_key = ?",
            (str(key),),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    item = dict(row) if not hasattr(row, "_mapping") else dict(row._mapping)
    if item.get("record_id") is None:
        return None
    return {"entity": item.get("entity"), "record_id": item.get("record_id"),
            "status": item.get("status")}
