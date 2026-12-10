"""SQLite substrate over STORAGE_PATH.

Schema belongs to app.migrations, never to connect(): a bare connection
opens the file and sets a busy_timeout, and creates no table.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

SQLITE_BUSY_TIMEOUT_MS = 15000
FASTAPI_SYNC_THREADPOOL = 40  # the default anyio threadpool the routes run on
DEFAULT_TENANT = "local"

_LOCK = threading.RLock()

#: Physical columns every entity table carries; the domain record is JSON.
COLUMNS = ["id", "tenant_id", "payload", "created_at", "updated_at"]


def _root() -> Path:
    root = Path(os.environ.get("STORAGE_PATH") or "data")
    root.mkdir(parents=True, exist_ok=True)
    return root


def db_path() -> Path:
    return _root() / "platform.db"


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path()), timeout=SQLITE_BUSY_TIMEOUT_MS / 1000.0,
                           check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=%d" % SQLITE_BUSY_TIMEOUT_MS)
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def enable_wal() -> None:
    """Switch the database file to WAL once, at boot. Idempotent."""
    conn = connect()
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.commit()
    finally:
        conn.close()


def _quote(identifier: str) -> str:
    return '"' + str(identifier).replace('"', '""') + '"'


def table_exists(entity: str, conn: Optional[sqlite3.Connection] = None) -> bool:
    own = conn is None
    conn = conn or connect()
    try:
        row = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
            (str(entity),),
        ).fetchone()
        return row is not None
    finally:
        if own:
            conn.close()


def _decode(row: sqlite3.Row) -> Dict[str, Any]:
    record: Dict[str, Any] = {}
    try:
        payload = json.loads(row["payload"] or "{}")
    except (TypeError, ValueError):
        payload = {}
    if isinstance(payload, dict):
        record.update(payload)
    record["id"] = row["id"]
    record["tenant_id"] = row["tenant_id"]
    return record


def save(entity: str, record: Dict[str, Any], tenant_id: str = DEFAULT_TENANT) -> Dict[str, Any]:
    entity = str(entity)
    tenant_id = str(tenant_id or DEFAULT_TENANT)
    data = {k: v for k, v in dict(record or {}).items() if k not in ("id", "tenant_id")}
    blob = json.dumps(data, sort_keys=True, default=str)
    with _LOCK:
        conn = connect()
        try:
            if not table_exists(entity, conn):
                raise sqlite3.OperationalError("no such table: %s" % entity)
            cur = conn.execute(
                "INSERT INTO %s (tenant_id, payload, created_at, updated_at) "
                "VALUES (?, ?, datetime('now'), datetime('now'))" % _quote(entity),
                (tenant_id, blob),
            )
            conn.commit()
            new_id = int(cur.lastrowid)
        finally:
            conn.close()
    out = dict(data)
    out["id"] = new_id
    out["tenant_id"] = tenant_id
    return out


def get(entity: str, record_id: int, tenant_id: str = DEFAULT_TENANT) -> Optional[Dict[str, Any]]:
    with _LOCK:
        conn = connect()
        try:
            if not table_exists(entity, conn):
                return None
            row = conn.execute(
                "SELECT id, tenant_id, payload FROM %s WHERE id=? AND tenant_id=?"
                % _quote(entity),
                (int(record_id), str(tenant_id)),
            ).fetchone()
            return _decode(row) if row is not None else None
        finally:
            conn.close()


def list_all(entity: str, tenant_id: str = DEFAULT_TENANT) -> List[Dict[str, Any]]:
    with _LOCK:
        conn = connect()
        try:
            if not table_exists(entity, conn):
                return []
            rows = conn.execute(
                "SELECT id, tenant_id, payload FROM %s WHERE tenant_id=? ORDER BY id"
                % _quote(entity),
                (str(tenant_id),),
            ).fetchall()
            return [_decode(row) for row in rows]
        finally:
            conn.close()


def update(entity: str, record_id: int, record: Dict[str, Any],
           tenant_id: str = DEFAULT_TENANT) -> Optional[Dict[str, Any]]:
    data = {k: v for k, v in dict(record or {}).items() if k not in ("id", "tenant_id")}
    blob = json.dumps(data, sort_keys=True, default=str)
    with _LOCK:
        conn = connect()
        try:
            if not table_exists(entity, conn):
                return None
            cur = conn.execute(
                "UPDATE %s SET payload=?, updated_at=datetime('now') "
                "WHERE id=? AND tenant_id=?" % _quote(entity),
                (blob, int(record_id), str(tenant_id)),
            )
            conn.commit()
            if cur.rowcount == 0:
                return None
        finally:
            conn.close()
    return get(entity, record_id, tenant_id=tenant_id)


def delete(entity: str, record_id: int, tenant_id: str = DEFAULT_TENANT) -> bool:
    with _LOCK:
        conn = connect()
        try:
            if not table_exists(entity, conn):
                return False
            cur = conn.execute(
                "DELETE FROM %s WHERE id=? AND tenant_id=?" % _quote(entity),
                (int(record_id), str(tenant_id)),
            )
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()
