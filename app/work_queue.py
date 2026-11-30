"""Durable idempotency ledger used by the domain outcomes."""

from __future__ import annotations

import datetime as _dt
import json

from app import store

PENDING = "pending"
PROCESSED = "processed"


def _conn():
    return store.connect()


def remember(key: str, entity: str, record_id) -> None:
    conn = _conn()
    try:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS work_queue (idempotency_key TEXT PRIMARY KEY, entity TEXT, record_id TEXT, status TEXT, payload TEXT, created_at TEXT)"
        )
        conn.execute(
            "INSERT OR REPLACE INTO work_queue VALUES (?,?,?,?,?,?)",
            (key, entity, str(record_id), PROCESSED, "{}", _dt.datetime.now(_dt.timezone.utc).isoformat()),
        )
        conn.commit()
    finally:
        conn.close()


def recall(key: str):
    conn = _conn()
    try:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS work_queue (idempotency_key TEXT PRIMARY KEY, entity TEXT, record_id TEXT, status TEXT, payload TEXT, created_at TEXT)"
        )
        row = conn.execute("SELECT * FROM work_queue WHERE idempotency_key = ?", (key,)).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    return {"entity": row[1], "record_id": row[2], "status": row[3]}


def enqueue(capability_id: str, payload: dict, idempotency_key=None, tenant_id: str = "local"):
    key = idempotency_key or f"{capability_id}-{_dt.datetime.now(_dt.timezone.utc).timestamp()}"
    conn = _conn()
    try:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS work_queue (idempotency_key TEXT PRIMARY KEY, entity TEXT, record_id TEXT, status TEXT, payload TEXT, created_at TEXT)"
        )
        conn.execute(
            "INSERT OR REPLACE INTO work_queue VALUES (?,?,?,?,?,?)",
            (key, capability, None, PENDING, json.dumps(payload or {}), _dt.datetime.now(_dt.timezone.utc).isoformat()),
        )
        conn.commit()
    finally:
        conn.close()
    return {"id": key, "status": PENDING, "payload": payload}
