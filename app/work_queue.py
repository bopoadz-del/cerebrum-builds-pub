"""Persistent work queue used by the domain outcome drill.

Its tables (work_queue, idempotency) are created by alembic 0001, never at
connect time. Items are tenant-scoped.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app import db as _db

PENDING = "pending"
PROCESSING = "processing"
PROCESSED = "processed"
FAILED = "failed"

_LOCK = threading.Lock()


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _connect():
    return _db.connect()


def _row(row) -> Dict[str, Any]:
    payload = row["payload"]
    try:
        decoded = json.loads(payload) if payload else {}
    except (TypeError, ValueError):
        decoded = {}
    result = row["result"]
    try:
        result_value = json.loads(result) if result else None
    except (TypeError, ValueError):
        result_value = result
    return {
        "id": int(row["id"]),
        "tenant_id": row["tenant_id"],
        "capability_id": row["capability_id"],
        "payload": decoded,
        "status": row["status"],
        "result": result_value,
        "idempotency_key": row["idempotency_key"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def enqueue(
    capability_id: str,
    payload: Dict[str, Any],
    idempotency_key: Optional[str] = None,
    tenant_id: str = "local",
) -> Dict[str, Any]:
    if not tenant_id:
        raise ValueError("tenant_id is required")
    with _LOCK:
        conn = _connect()
        try:
            stamp = _now()
            cursor = conn.execute(
                "INSERT INTO work_queue (tenant_id, capability_id, payload, status, "
                "idempotency_key, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                [
                    tenant_id,
                    capability_id,
                    json.dumps(payload, default=str),
                    PENDING,
                    idempotency_key,
                    stamp,
                    stamp,
                ],
            )
            conn.commit()
            item_id = int(cursor.lastrowid)
        finally:
            conn.close()
    return get(item_id, tenant_id=tenant_id) or {}


def get(item_id: int, tenant_id: str = "local") -> Optional[Dict[str, Any]]:
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT * FROM work_queue WHERE id = ? AND tenant_id = ?",
            [int(item_id), tenant_id],
        ).fetchone()
    finally:
        conn.close()
    return _row(row) if row is not None else None


def claim_pending(item_id: int, tenant_id: str = "local") -> Optional[Dict[str, Any]]:
    with _LOCK:
        conn = _connect()
        try:
            cursor = conn.execute(
                "UPDATE work_queue SET status = ?, updated_at = ? "
                "WHERE id = ? AND tenant_id = ? AND status = ?",
                [PROCESSING, _now(), int(item_id), tenant_id, PENDING],
            )
            conn.commit()
            changed = cursor.rowcount
        finally:
            conn.close()
    if not changed:
        return None
    return get(item_id, tenant_id=tenant_id)


def mark(
    item_id: int,
    status: str,
    result: Optional[Dict[str, Any]] = None,
    from_status: Optional[str] = None,
    tenant_id: str = "local",
) -> Optional[Dict[str, Any]]:
    if status not in (PENDING, PROCESSING, PROCESSED, FAILED):
        raise ValueError("unknown queue status: " + str(status))
    with _LOCK:
        conn = _connect()
        try:
            if from_status:
                cursor = conn.execute(
                    "UPDATE work_queue SET status = ?, result = ?, updated_at = ? "
                    "WHERE id = ? AND tenant_id = ? AND status = ?",
                    [status, json.dumps(result, default=str) if result is not None else None,
                     _now(), int(item_id), tenant_id, from_status],
                )
            else:
                cursor = conn.execute(
                    "UPDATE work_queue SET status = ?, result = ?, updated_at = ? "
                    "WHERE id = ? AND tenant_id = ?",
                    [status, json.dumps(result, default=str) if result is not None else None,
                     _now(), int(item_id), tenant_id],
                )
            conn.commit()
            changed = cursor.rowcount
        finally:
            conn.close()
    return get(item_id, tenant_id=tenant_id) if changed else None


def recall(key: str) -> Optional[Dict[str, Any]]:
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT entity, record_id FROM idempotency WHERE key = ? ORDER BY id DESC",
            [str(key)],
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    return {"entity": row["entity"], "record_id": int(row["record_id"])}


def remember(key: str, entity: str, record_id: int, tenant_id: str = "local") -> None:
    conn = _connect()
    try:
        conn.execute(
            "INSERT INTO idempotency (tenant_id, key, entity, record_id, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            [tenant_id, str(key), entity, int(record_id), _now()],
        )
        conn.commit()
    finally:
        conn.close()


def list_pending(tenant_id: str = "local") -> List[Dict[str, Any]]:
    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT * FROM work_queue WHERE tenant_id = ? AND status = ? ORDER BY id",
            [tenant_id, PENDING],
        ).fetchall()
    finally:
        conn.close()
    return [_row(row) for row in rows]
