"""Tenant-scoped persistence over the database ``app.db`` selects.

Schema belongs to Alembic: ``connect()`` never issues CREATE TABLE. Every
capability entity is a real table named exactly as its handler module stem,
and every table carries ``tenant_id``.
"""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional

from app import db

STORAGE_ROOT_ENV = "STORAGE_PATH"
DATABASE_FILENAME = "platform.db"
SQLITE_BUSY_TIMEOUT_MS = db.SQLITE_BUSY_TIMEOUT_MS
FASTAPI_SYNC_THREADPOOL = 40

#: The columns this store writes for every entity table. The migration
#: creates exactly these beside the entity's own declared columns.
COLUMNS: Dict[str, List[str]] = {}

BASE_COLUMNS = (
    "id",
    "tenant_id",
    "reference",
    "status",
    "data",
    "created_at",
    "updated_at",
)

_WRITE_RETRIES = 8


def db_path():
    return db.sqlite_path()


def connect() -> Any:
    return db.connect()


def enable_wal() -> None:
    if db.backend_name() != "sqlite":
        return
    conn = db.connect()
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.commit()
    finally:
        conn.close()


def columns_for(entity: str) -> List[str]:
    return list(COLUMNS.get(entity) or BASE_COLUMNS)


def _placeholder() -> str:
    return "%s" if db.backend_name() == "postgres" else "?"


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _quote(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


def _row_to_dict(row: Any, cols: Iterable[str]) -> Dict[str, Any]:
    record: Dict[str, Any] = {}
    for key in cols:
        try:
            value = row[key]
        except (KeyError, IndexError):
            continue
        record[key] = value
    blob = record.pop("data", None)
    if blob not in (None, ""):
        try:
            extra = json.loads(blob)
        except (TypeError, ValueError):
            extra = None
        if isinstance(extra, dict):
            merged = dict(extra)
            merged.update(record)
            record = merged
    return record


def _read_columns(conn: Any, entity: str) -> List[str]:
    try:
        cur = conn.execute("SELECT * FROM %s LIMIT 0" % _quote(entity))
    except Exception:
        return columns_for(entity)
    description = getattr(cur, "description", None) or []
    names = [str(item[0]) for item in description]
    return names or columns_for(entity)


def _split(entity: str, record: Dict[str, Any]) -> tuple[Dict[str, Any], Dict[str, Any]]:
    known = set(columns_for(entity))
    direct: Dict[str, Any] = {}
    extra: Dict[str, Any] = {}
    for key, value in dict(record or {}).items():
        if key in known:
            direct[key] = value
        else:
            extra[key] = value
    return direct, extra


def save(entity: str, record: Dict[str, Any], tenant_id: Optional[str] = None) -> Dict[str, Any]:
    entity = str(entity)
    record = dict(record or {})
    tenant = str(tenant_id if tenant_id is not None else record.get("tenant_id") or "")
    if not tenant:
        raise ValueError("tenant_id is required to store a record")
    direct, extra = _split(entity, record)
    identifier = direct.get("id") or record.get("id") or uuid.uuid4().hex
    now = _now()
    row = {
        "id": str(identifier),
        "tenant_id": tenant,
        "reference": direct.get("reference") or record.get("reference") or "",
        "status": direct.get("status") or record.get("status") or "open",
        "data": json.dumps(extra, sort_keys=True, default=str),
        "created_at": direct.get("created_at") or now,
        "updated_at": now,
    }
    sql = (
        "INSERT INTO %s (%s) VALUES (%s)"
        % (
            _quote(entity),
            ", ".join(_quote(c) for c in BASE_COLUMNS),
            ", ".join(_placeholder() for _ in BASE_COLUMNS),
        )
    )
    values = [row[c] for c in BASE_COLUMNS]
    last: Exception | None = None
    for attempt in range(_WRITE_RETRIES):
        conn = db.connect()
        try:
            conn.execute(sql, values)
            conn.commit()
            last = None
            break
        except sqlite3.OperationalError as exc:
            last = exc
            if "locked" not in str(exc).lower() and "busy" not in str(exc).lower():
                raise
            time.sleep(0.05 * (attempt + 1))
        finally:
            conn.close()
    if last is not None:
        raise last
    stored = dict(extra)
    stored.update({k: v for k, v in row.items() if k != "data"})
    return stored


def get(entity: str, record_id: Any, tenant_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    conn = db.connect()
    try:
        cols = _read_columns(conn, entity)
        sql = "SELECT * FROM %s WHERE id = %s" % (_quote(entity), _placeholder())
        params: List[Any] = [str(record_id)]
        if tenant_id is not None:
            sql += " AND tenant_id = " + _placeholder()
            params.append(str(tenant_id))
        sql += " LIMIT 1"
        cur = conn.execute(sql, params)
        row = cur.fetchone()
        if row is None:
            return None
        return _row_to_dict(row, cols)
    except Exception:
        return None
    finally:
        conn.close()


def list_all(entity: str, tenant_id: Optional[str] = None) -> List[Dict[str, Any]]:
    conn = db.connect()
    try:
        cols = _read_columns(conn, entity)
        sql = "SELECT * FROM %s" % _quote(entity)
        params: List[Any] = []
        if tenant_id is not None:
            sql += " WHERE tenant_id = " + _placeholder()
            params.append(str(tenant_id))
        # ``created_at`` is written at save time at whole-second resolution, so
        # records saved in the same second share it. rowid is SQLite's
        # insertion order and keeps list_all stable across a backup/restore
        # round trip, where ordering by a random record id would not.
        sql += " ORDER BY created_at ASC, rowid ASC"
        cur = conn.execute(sql, params)
        return [_row_to_dict(row, cols) for row in cur.fetchall()]
    finally:
        conn.close()


def query(entity: str, tenant_id: Optional[str] = None, **filters: Any) -> List[Dict[str, Any]]:
    rows = list_all(entity, tenant_id=tenant_id)
    if not filters:
        return rows
    out = []
    for row in rows:
        if all(row.get(key) == value for key, value in filters.items()):
            out.append(row)
    return out


def update(entity: str, record_id: Any, changes: Dict[str, Any], tenant_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    current = get(entity, record_id, tenant_id=tenant_id)
    if current is None:
        return None
    merged = dict(current)
    merged.update(dict(changes or {}))
    identifier = merged.pop("id")
    if "tenant_id" in merged and tenant_id is not None:
        merged.pop("tenant_id", None)
    conn = db.connect()
    try:
        _delete_row(conn, entity, identifier, tenant_id)
        conn.commit()
    finally:
        conn.close()
    merged["id"] = identifier
    return save(entity, merged, tenant_id=tenant_id or current.get("tenant_id"))


def delete(entity: str, record_id: Any, tenant_id: Optional[str] = None) -> bool:
    conn = db.connect()
    try:
        removed = _delete_row(conn, entity, record_id, tenant_id)
        conn.commit()
        return removed > 0
    finally:
        conn.close()


def _delete_row(conn: Any, entity: str, record_id: Any, tenant_id: Optional[str]) -> int:
    sql = "DELETE FROM %s WHERE id = %s" % (_quote(entity), _placeholder())
    params: List[Any] = [str(record_id)]
    if tenant_id is not None:
        sql += " AND tenant_id = " + _placeholder()
        params.append(str(tenant_id))
    cur = conn.execute(sql, params)
    return int(getattr(cur, "rowcount", 0) or 0)
