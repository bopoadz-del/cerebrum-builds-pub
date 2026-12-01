"""Small durable work queue used by the domain kernel's process outcome."""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Dict, Optional

from app import store

PENDING = "pending"
PROCESSING = "processing"
PROCESSED = "processed"
FAILED = "failed"

_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS work_queue ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, "
    "capability_id TEXT NOT NULL, tenant_id TEXT NOT NULL, "
    "payload TEXT NOT NULL, status TEXT NOT NULL, "
    "idempotency_key TEXT, result TEXT)"
)


def _connect():
    conn = store.connect()
    if store._db.backend_name() == "sqlite":
        conn.execute(_SCHEMA)
    return conn


def _row(row) -> Dict[str, Any]:
    data = dict(row) if not isinstance(row, dict) else dict(row)
    payload = data.get("payload")
    if isinstance(payload, str):
        try:
            data["payload"] = json.loads(payload)
        except ValueError:
            data["payload"] = {}
    result = data.get("result")
    if isinstance(result, str) and result:
        try:
            data["result"] = json.loads(result)
        except ValueError:
            pass
    return data


def enqueue(capability_id: str, payload: Dict[str, Any], idempotency_key: Optional[str] = None,
            tenant_id: str = "platform") -> Dict[str, Any]:
    conn = _connect()
    try:
        cur = conn.execute(
            "INSERT INTO work_queue (capability_id, tenant_id, payload, status, idempotency_key) "
            "VALUES (?, ?, ?, ?, ?)",
            (capability_id, tenant_id, json.dumps(payload, default=str), PENDING, idempotency_key),
        )
        conn.commit()
        return get(int(cur.lastrowid), tenant_id=tenant_id) or {}
    finally:
        conn.close()


def get(item_id: int, tenant_id: str = "platform") -> Optional[Dict[str, Any]]:
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT * FROM work_queue WHERE id = ? AND tenant_id = ?", (item_id, tenant_id),
        ).fetchone()
        return _row(row) if row is not None else None
    finally:
        conn.close()


def claim_pending(item_id: int, tenant_id: str = "platform") -> Optional[Dict[str, Any]]:
    conn = _connect()
    try:
        cur = conn.execute(
            "UPDATE work_queue SET status = ? WHERE id = ? AND tenant_id = ? AND status = ?",
            (PROCESSING, item_id, tenant_id, PENDING),
        )
        conn.commit()
        if cur.rowcount == 0:
            return None
        row = conn.execute("SELECT * FROM work_queue WHERE id = ?", (item_id,)).fetchone()
        return _row(row) if row is not None else None
    finally:
        conn.close()


def mark(item_id: int, status: str, result: Any, from_status: Optional[str] = None) -> Optional[Dict[str, Any]]:
    conn = _connect()
    try:
        sql = "UPDATE work_queue SET status = ?, result = ? WHERE id = ?"
        args: list[Any] = [status, json.dumps(result, default=str), item_id]
        if from_status:
            sql += " AND status = ?"
            args.append(from_status)
        conn.execute(sql, args)
        conn.commit()
        row = conn.execute("SELECT * FROM work_queue WHERE id = ?", (item_id,)).fetchone()
        return _row(row) if row is not None else None
    finally:
        conn.close()


def recall(idempotency_key: str) -> Optional[Dict[str, Any]]:
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT * FROM work_queue WHERE idempotency_key = ?", (idempotency_key,),
        ).fetchone()
        if row is None:
            return None
        data = _row(row)
        payload = data.get("payload") if isinstance(data.get("payload"), dict) else {}
        return {
            "entity": payload.get("entity") or data.get("capability_id"),
            "record_id": payload.get("record_id"),
            "id": data.get("id"),
        }
    finally:
        conn.close()


def remember(idempotency_key: str, entity: str, record_id: int) -> None:
    conn = _connect()
    try:
        conn.execute(
            "INSERT INTO work_queue (capability_id, tenant_id, payload, status, idempotency_key) "
            "VALUES (?, ?, ?, ?, ?)",
            (entity, "platform", json.dumps({"entity": entity, "record_id": record_id}),
             PROCESSED, idempotency_key),
        )
        conn.commit()
    finally:
        conn.close()
