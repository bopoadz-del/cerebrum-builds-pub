"""Durable work queue with idempotent create recall."""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Dict, Optional

from app import store

PENDING = "pending"
PROCESSING = "processing"
PROCESSED = "processed"
FAILED = "failed"


def _conn() -> sqlite3.Connection:
    return store.connect()


def _row(row: sqlite3.Row) -> Dict[str, Any]:
    out = {
        "id": row["id"],
        "capability_id": row["capability_id"],
        "status": row["status"],
        "tenant_id": row["tenant_id"],
        "idempotency_key": row["idempotency_key"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }
    try:
        out["payload"] = json.loads(row["payload"] or "{}")
    except (TypeError, ValueError):
        out["payload"] = {}
    try:
        out["result"] = json.loads(row["result"]) if row["result"] else None
    except (TypeError, ValueError):
        out["result"] = row["result"]
    return out


def enqueue(capability_id: str, payload: Dict[str, Any],
            idempotency_key: Optional[str] = None,
            tenant_id: str = store.DEFAULT_TENANT) -> Dict[str, Any]:
    item = {
        "id": None, "capability_id": str(capability_id),
        "status": PENDING, "tenant_id": str(tenant_id),
        "idempotency_key": idempotency_key, "payload": dict(payload or {}),
    }
    conn = _conn()
    try:
        cur = conn.execute(
            "INSERT INTO work_queue (capability_id, payload, status, idempotency_key, tenant_id) "
            "VALUES (?, ?, ?, ?, ?)",
            (item["capability_id"], json.dumps(item["payload"], sort_keys=True, default=str),
             PENDING, idempotency_key, item["tenant_id"]),
        )
        conn.commit()
        item["id"] = int(cur.lastrowid)
    finally:
        conn.close()
    return item


def get(item_id: int, tenant_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    conn = _conn()
    try:
        if tenant_id is None:
            row = conn.execute("SELECT * FROM work_queue WHERE id=?", (int(item_id),)).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM work_queue WHERE id=? AND tenant_id=?",
                (int(item_id), str(tenant_id)),
            ).fetchone()
        return _row(row) if row else None
    finally:
        conn.close()


def claim_pending(item_id: int, tenant_id: str = store.DEFAULT_TENANT) -> Optional[Dict[str, Any]]:
    conn = _conn()
    try:
        cur = conn.execute(
            "UPDATE work_queue SET status=?, updated_at=datetime('now') "
            "WHERE id=? AND status=? AND tenant_id=?",
            (PROCESSING, int(item_id), PENDING, str(tenant_id)),
        )
        conn.commit()
        if cur.rowcount == 0:
            return None
    finally:
        conn.close()
    return get(item_id, tenant_id=str(tenant_id))


def mark(item_id: int, status: str, result: Any = None,
         from_status: Optional[str] = None) -> Optional[Dict[str, Any]]:
    conn = _conn()
    try:
        params: list = [status, json.dumps(result, sort_keys=True, default=str), int(item_id)]
        sql = "UPDATE work_queue SET status=?, result=?, updated_at=datetime('now') WHERE id=?"
        if from_status is not None:
            sql += " AND status=?"
            params.append(from_status)
        cur = conn.execute(sql, tuple(params))
        conn.commit()
        if cur.rowcount == 0:
            return None
    finally:
        conn.close()
    return get(item_id)


def remember(key: str, entity: str, record_id: int) -> None:
    conn = _conn()
    try:
        conn.execute(
            "INSERT OR REPLACE INTO idempotency (key, entity, record_id) VALUES (?, ?, ?)",
            (str(key), str(entity), int(record_id)),
        )
        conn.commit()
    finally:
        conn.close()


def recall(key: str) -> Optional[Dict[str, Any]]:
    conn = _conn()
    try:
        row = conn.execute(
            "SELECT key, entity, record_id FROM idempotency WHERE key=?", (str(key),)
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()
