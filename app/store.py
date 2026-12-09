"""Tenant-scoped SQLite/Postgres persistence over the Alembic schema.

Every connection comes from :mod:`app.db` -- this module opens no database of
its own, so a set ``DATABASE_URL`` is honoured rather than silently ignored.
``connect()`` never issues CREATE TABLE: the schema belongs to Alembic.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional

from app import db
from app.models import MODELS

SQLITE_BUSY_TIMEOUT_MS = db.SQLITE_BUSY_TIMEOUT_MS
FASTAPI_SYNC_THREADPOOL = 40

BASE_COLUMNS = ["id", "tenant_id", "created_at", "updated_at"]


def db_path():
    return db.sqlite_path()


def connect():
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


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _fields_of(entity: str) -> List[str]:
    cls = MODELS.get(entity)
    return list(getattr(cls, "FIELDS", []) or [])


def columns_of(entity: str) -> List[str]:
    return BASE_COLUMNS[:-1] + _fields_of(entity) + ["created_at", "updated_at"]


def _encode(value: Any) -> Any:
    if isinstance(value, bool):
        return 1 if value else 0
    if isinstance(value, (dict, list)):
        return json.dumps(value, sort_keys=True)
    if value is None:
        return None
    if isinstance(value, (int, float, str)):
        return value
    return str(value)


def _row(conn, sql: str, params: Iterable[Any] = ()) -> List[Dict[str, Any]]:
    cur = conn.execute(sql, tuple(params))
    rows = cur.fetchall()
    out: List[Dict[str, Any]] = []
    for row in rows:
        if hasattr(row, "keys"):
            out.append({k: row[k] for k in row.keys()})
        else:
            out.append(dict(row))
    return out


def save(entity: str, record: Dict[str, Any], tenant_id: str = "local") -> Dict[str, Any]:
    """Persist one record for one tenant and return it (with its id)."""
    data = dict(record or {})
    columns = columns_of(entity)
    row = {"tenant_id": tenant_id,
           "created_at": data.get("created_at") or _now(),
           "updated_at": _now()}
    supplied_id = data.get("id")
    if supplied_id not in (None, ""):
        row["id"] = int(supplied_id)
    for name in _fields_of(entity):
        row[name] = _encode(data.get(name))
    for name in data:
        if name in columns and name not in row:
            row[name] = _encode(data[name])
    names = [c for c in columns if c in row]
    placeholders = ", ".join("?" for _ in names)
    sql = "INSERT INTO %s (%s) VALUES (%s)" % (entity, ", ".join(names), placeholders)
    conn = connect()
    try:
        cursor = conn.execute(sql, tuple(row[name] for name in names))
        conn.commit()
        record_id = row["id"] if "id" in row else cursor.lastrowid
    finally:
        conn.close()
    stored = {name: row.get(name) for name in columns}
    stored["id"] = record_id
    return stored


def get(entity: str, record_id: str, tenant_id: str = "local") -> Optional[Dict[str, Any]]:
    conn = connect()
    try:
        rows = _row(conn, "SELECT * FROM %s WHERE id = ? AND tenant_id = ?" % entity,
                    (record_id, tenant_id))
    finally:
        conn.close()
    return rows[0] if rows else None


def list_all(entity: str, tenant_id: str = "local") -> List[Dict[str, Any]]:
    conn = connect()
    try:
        return _row(conn, "SELECT * FROM %s WHERE tenant_id = ? ORDER BY created_at" % entity,
                    (tenant_id,))
    finally:
        conn.close()


def query(entity: str, where: Optional[Dict[str, Any]] = None,
          tenant_id: str = "local") -> List[Dict[str, Any]]:
    clauses = ["tenant_id = ?"]
    params: List[Any] = [tenant_id]
    for name, value in (where or {}).items():
        if name not in columns_of(entity):
            continue
        clauses.append("%s = ?" % name)
        params.append(_encode(value))
    conn = connect()
    try:
        return _row(conn, "SELECT * FROM %s WHERE %s" % (entity, " AND ".join(clauses)), params)
    finally:
        conn.close()


def update(entity: str, record_id: str, record: Dict[str, Any],
           tenant_id: str = "local") -> Optional[Dict[str, Any]]:
    existing = get(entity, record_id, tenant_id)
    if existing is None:
        return None
    merged = dict(existing)
    for name in _fields_of(entity):
        if name in record and record[name] is not None:
            merged[name] = _encode(record[name])
    merged["updated_at"] = _now()
    names = [name for name in columns_of(entity) if name in merged and name not in ("id", "created_at")]
    assignments = ", ".join("%s = ?" % name for name in names)
    conn = connect()
    try:
        conn.execute("UPDATE %s SET %s WHERE id = ? AND tenant_id = ?" % (entity, assignments),
                     tuple(merged[name] for name in names) + (record_id, tenant_id))
        conn.commit()
    finally:
        conn.close()
    return get(entity, record_id, tenant_id)


def delete(entity: str, record_id: str, tenant_id: str = "local") -> bool:
    conn = connect()
    try:
        cur = conn.execute("DELETE FROM %s WHERE id = ? AND tenant_id = ?" % entity,
                           (record_id, tenant_id))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def find_one(entity: str, where: Dict[str, Any], tenant_id: str = "local") -> Optional[Dict[str, Any]]:
    rows = query(entity, where, tenant_id)
    return rows[0] if rows else None
