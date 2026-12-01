"""A durable, tenant-scoped work queue used by the domain outcome drill."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from app import db as _db

PENDING = "pending"
PROCESSING = "processing"
PROCESSED = "processed"
FAILED = "failed"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _q(sql: str) -> str:
    return sql.replace("?", "%s") if _db.backend_name() == "postgres" else sql


def _conn():
    conn = _db.connect()
    if _db.backend_name() == "postgres":
        cursor = conn.cursor()
        cursor.execute(
            "CREATE TABLE IF NOT EXISTS work_queue ("
            "id SERIAL PRIMARY KEY, capability_id TEXT NOT NULL, payload TEXT NOT NULL, "
            "status TEXT NOT NULL, result TEXT, idempotency_key TEXT, "
            "tenant_id TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)"
        )
        cursor.execute(
            "CREATE TABLE IF NOT EXISTS idempotency ("
            "key TEXT PRIMARY KEY, entity TEXT NOT NULL, record_id TEXT NOT NULL, "
            "created_at TEXT NOT NULL)"
        )
        conn.commit()
    else:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS work_queue ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, capability_id TEXT NOT NULL, "
            "payload TEXT NOT NULL, status TEXT NOT NULL, result TEXT, "
            "idempotency_key TEXT, tenant_id TEXT NOT NULL, "
            "created_at TEXT NOT NULL, updated_at TEXT NOT NULL)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS idempotency ("
            "key TEXT PRIMARY KEY, entity TEXT NOT NULL, record_id TEXT NOT NULL, "
            "created_at TEXT NOT NULL)"
        )
        conn.commit()
    return conn


def _rows(conn, sql: str, params: tuple) -> list[dict[str, Any]]:
    cursor = conn.cursor()
    cursor.execute(_q(sql), params)
    names = [d[0] for d in (cursor.description or [])]
    out = []
    for row in cursor.fetchall():
        out.append(dict(zip(names, row)))
    return out


def _decode(row: Dict[str, Any]) -> Dict[str, Any]:
    item = dict(row)
    for key in ("payload", "result"):
        raw = item.get(key)
        if isinstance(raw, str):
            try:
                item[key] = json.loads(raw)
            except ValueError:
                item[key] = None
    return item


def enqueue(capability_id: str, payload: Dict[str, Any], *,
            idempotency_key: Optional[str] = None, tenant_id: str) -> Dict[str, Any]:
    conn = _conn()
    try:
        now = _now()
        cursor = conn.cursor()
        cursor.execute(
            _q("INSERT INTO work_queue (capability_id, payload, status, result, "
               "idempotency_key, tenant_id, created_at, updated_at) "
               "VALUES (?, ?, ?, NULL, ?, ?, ?, ?)"),
            (capability_id, json.dumps(payload, default=str), PENDING,
             idempotency_key, tenant_id, now, now),
        )
        conn.commit()
        new_id = cursor.lastrowid if _db.backend_name() != "postgres" else None
        if new_id is None:
            cursor.execute(_q("SELECT id FROM work_queue ORDER BY id DESC LIMIT 1"))
            new_id = cursor.fetchone()[0]
    finally:
        conn.close()
    return get(int(new_id), tenant_id=tenant_id) or {}


def get(item_id: int, tenant_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    conn = _conn()
    try:
        sql = "SELECT * FROM work_queue WHERE id = ?"
        params: tuple = (item_id,)
        if tenant_id is not None:
            sql += " AND tenant_id = ?"
            params = (item_id, tenant_id)
        rows = _rows(conn, sql, params)
    finally:
        conn.close()
    return _decode(rows[0]) if rows else None


def claim_pending(item_id: int, tenant_id: str) -> Optional[Dict[str, Any]]:
    current = get(item_id, tenant_id=tenant_id)
    if current is None or current.get("status") != PENDING:
        return None
    conn = _conn()
    try:
        cursor = conn.cursor()
        cursor.execute(
            _q("UPDATE work_queue SET status = ?, updated_at = ? "
               "WHERE id = ? AND tenant_id = ? AND status = ?"),
            (PROCESSING, _now(), item_id, tenant_id, PENDING),
        )
        conn.commit()
        changed = cursor.rowcount
    finally:
        conn.close()
    return get(item_id, tenant_id=tenant_id) if changed else None


def mark(item_id: int, status: str, result: Any, *,
         from_status: Optional[str] = None) -> Optional[Dict[str, Any]]:
    conn = _conn()
    try:
        sql = "UPDATE work_queue SET status = ?, result = ?, updated_at = ? WHERE id = ?"
        params: tuple = (status, json.dumps(result, default=str), _now(), item_id)
        if from_status:
            sql += " AND status = ?"
            params = params + (from_status,)
        cursor = conn.cursor()
        cursor.execute(_q(sql), params)
        conn.commit()
        changed = cursor.rowcount
    finally:
        conn.close()
    return get(item_id) if changed else None


def remember(key: str, entity: str, record_id: int) -> None:
    conn = _conn()
    try:
        cursor = conn.cursor()
        cursor.execute(
            _q("INSERT INTO idempotency (key, entity, record_id, created_at) "
               "VALUES (?, ?, ?, ?)"),
            (key, entity, str(record_id), _now()),
        )
        conn.commit()
    finally:
        conn.close()


def recall(key: str) -> Optional[Dict[str, str]]:
    conn = _conn()
    try:
        rows = _rows(conn, "SELECT * FROM idempotency WHERE key = ?", (key,))
    finally:
        conn.close()
    return rows[0] if rows else None
