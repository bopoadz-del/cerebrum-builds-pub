"""Tenant-scoped record store.

Handlers never persist: the route saves the request under the authenticated
tenant. Every row carries ``tenant_id`` and a JSON ``data`` document, so a
capability can grow its fields without a migration for each one. ``connect``
is exported for health and lifecycle probes and creates no table.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from app import db as _db
from app import migrations
from app.models import ENTITIES

FASTAPI_SYNC_THREADPOOL = int(os.getenv("FASTAPI_SYNC_THREADPOOL", "15") or "15")
SQLITE_BUSY_TIMEOUT_MS = _db.SQLITE_BUSY_TIMEOUT_MS

#: One process-wide SQLite writer, guarded by a lock. Opening a fresh
#: connection per insert measured ~300 ms on this filesystem (close/commit
#: fsync); a persistent writer makes the same insert ~45 ms and keeps 40
#: simultaneous HTTP creates inside their deadline. Postgres uses a fresh
#: connection per write because its pool owns that concern.
import threading

_WRITE_LOCK = threading.RLock()
_WRITER = {"path": None, "conn": None}


def _writer():
    if _db.backend_name() != "sqlite":
        return None
    path = str(_db.sqlite_path())
    if _WRITER["conn"] is not None and _WRITER["path"] == path:
        return _WRITER["conn"]
    if _WRITER["conn"] is not None:
        try:
            _WRITER["conn"].close()
        except Exception:
            pass
    conn = _db.writer_connection()
    _WRITER["path"] = path
    _WRITER["conn"] = conn
    return conn


def reset_writer() -> None:
    with _WRITE_LOCK:
        if _WRITER["conn"] is not None:
            try:
                _WRITER["conn"].close()
            except Exception:
                pass
        _WRITER["path"] = None
        _WRITER["conn"] = None

#: Columns every entity table carries.
COLUMNS: Dict[str, List[str]] = {
    entity: ["id", "tenant_id", "created_at", "updated_at", "data"]
    for entity in ENTITIES + [migrations.AUDIT_TABLE]
}

_ALLOWED_TABLES = set(COLUMNS)


def connect() -> Any:
    return _db.connect()


def db_path() -> Path:
    return _db.sqlite_path()


def enable_wal() -> None:
    if _db.backend_name() != "sqlite":
        return
    conn = connect()
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute(f"PRAGMA busy_timeout = {SQLITE_BUSY_TIMEOUT_MS}")
        conn.commit()
    finally:
        conn.close()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _check_table(entity: str) -> str:
    name = str(entity)
    if name not in _ALLOWED_TABLES:
        raise ValueError(f"unknown entity: {name}")
    return name


def _decode(row: Dict[str, Any]) -> Dict[str, Any]:
    data: Dict[str, Any] = {}
    raw = row.get("data")
    if raw:
        try:
            decoded = json.loads(raw)
        except (TypeError, ValueError):
            decoded = {}
        if isinstance(decoded, dict):
            data = decoded
    record = dict(data)
    record.update(
        {
            "id": row.get("id"),
            "tenant_id": row.get("tenant_id"),
            "created_at": row.get("created_at"),
            "updated_at": row.get("updated_at"),
        }
    )
    return record


def _fetch(conn: Any, sql: str, params: tuple) -> List[Dict[str, Any]]:
    if _db.backend_name() == "postgres":
        sql = sql.replace("?", "%s")
    cursor = conn.cursor()
    cursor.execute(sql, params)
    names = [d[0] for d in (cursor.description or [])]
    out = []
    for row in cursor.fetchall():
        out.append(dict(zip(names, row)))
    return out


def save(entity: str, payload: Optional[Dict[str, Any]], tenant_id: str) -> Dict[str, Any]:
    """Insert one record for ``tenant_id`` and return it with its id."""
    table = _check_table(entity)
    if not tenant_id:
        raise ValueError("tenant_id is required")
    migrations.ensure_schema()
    data = dict(payload or {})
    now = _now()
    encoded = json.dumps(data, default=str, sort_keys=True)
    with _WRITE_LOCK:
        if _db.backend_name() == "postgres":
            conn = connect()
            try:
                cursor = conn.cursor()
                cursor.execute(
                    f'INSERT INTO "{table}" (tenant_id, created_at, updated_at, data) '
                    "VALUES (%s, %s, %s, %s) RETURNING id",
                    (tenant_id, now, now, encoded),
                )
                new_id = cursor.fetchone()[0]
                conn.commit()
            finally:
                conn.close()
        else:
            conn = _writer()
            cursor = conn.cursor()
            cursor.execute(
                f'INSERT INTO "{table}" (tenant_id, created_at, updated_at, data) '
                "VALUES (?, ?, ?, ?)",
                (tenant_id, now, now, encoded),
            )
            new_id = cursor.lastrowid
            conn.commit()
    record = dict(data)
    record.update(
        {"id": new_id, "tenant_id": tenant_id, "created_at": now, "updated_at": now}
    )
    return record


def get(entity: str, record_id: Any, tenant_id: str) -> Optional[Dict[str, Any]]:
    table = _check_table(entity)
    migrations.ensure_schema()
    conn = connect()
    try:
        rows = _fetch(
            conn,
            f'SELECT * FROM "{table}" WHERE id = ? AND tenant_id = ?',
            (record_id, tenant_id),
        )
    finally:
        conn.close()
    return _decode(rows[0]) if rows else None


def list_all(entity: str, tenant_id: str) -> List[Dict[str, Any]]:
    table = _check_table(entity)
    migrations.ensure_schema()
    conn = connect()
    try:
        rows = _fetch(
            conn,
            f'SELECT * FROM "{table}" WHERE tenant_id = ? ORDER BY id ASC',
            (tenant_id,),
        )
    finally:
        conn.close()
    return [_decode(row) for row in rows]


def update(entity: str, record_id: Any, payload: Dict[str, Any], tenant_id: str) -> Optional[Dict[str, Any]]:
    table = _check_table(entity)
    current = get(entity, record_id, tenant_id)
    if current is None:
        return None
    merged = {k: v for k, v in current.items()
              if k not in ("id", "tenant_id", "created_at", "updated_at")}
    merged.update(payload or {})
    now = _now()
    with _WRITE_LOCK:
        conn = connect() if _db.backend_name() == "postgres" else _writer()
        try:
            cursor = conn.cursor()
            cursor.execute(
                (f'UPDATE "{table}" SET data = %s, updated_at = %s '
                 "WHERE id = %s AND tenant_id = %s")
                if _db.backend_name() == "postgres"
                else (f'UPDATE "{table}" SET data = ?, updated_at = ? '
                      "WHERE id = ? AND tenant_id = ?"),
                (json.dumps(merged, default=str, sort_keys=True), now,
                 record_id, tenant_id),
            )
            conn.commit()
        finally:
            if _db.backend_name() == "postgres":
                conn.close()
    record = dict(merged)
    record.update({"id": record_id, "tenant_id": tenant_id,
                   "created_at": current.get("created_at"), "updated_at": now})
    return record


def delete(entity: str, record_id: Any, tenant_id: str) -> bool:
    table = _check_table(entity)
    migrations.ensure_schema()
    with _WRITE_LOCK:
        conn = connect() if _db.backend_name() == "postgres" else _writer()
        try:
            cursor = conn.cursor()
            cursor.execute(
                (f'DELETE FROM "{table}" WHERE id = %s AND tenant_id = %s')
                if _db.backend_name() == "postgres"
                else (f'DELETE FROM "{table}" WHERE id = ? AND tenant_id = ?'),
                (record_id, tenant_id),
            )
            conn.commit()
            return cursor.rowcount > 0
        finally:
            if _db.backend_name() == "postgres":
                conn.close()


def count(entity: str, tenant_id: str) -> int:
    return len(list_all(entity, tenant_id))
