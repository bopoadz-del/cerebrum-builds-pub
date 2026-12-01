"""Tenant-scoped persistence over the database app.db selects.

The schema belongs to Alembic: connect() never creates a table.  Every row
carries the tenant that owns it, and every read is filtered by that tenant,
so one tenant can never see another's record.
"""

from __future__ import annotations

import os
import sqlite3
from typing import Any, Dict, Iterable, List, Optional

from app import db as _db
from app.models import MODELS

SQLITE_BUSY_TIMEOUT_MS = int(os.getenv("SQLITE_BUSY_TIMEOUT_MS", "30000"))
FASTAPI_SYNC_THREADPOOL = int(os.getenv("FASTAPI_SYNC_THREADPOOL", "40"))

#: entity -> ordered column names (capability FIELDS, without the row id).
COLUMNS: Dict[str, List[str]] = {
    cap: list(getattr(cls, "FIELDS", []) or []) for cap, cls in MODELS.items()
}


def db_path():
    return _db.sqlite_path()


def connect():
    return _db.connect()


def enable_wal() -> None:
    """Switch the SQLite file to WAL once, at the boot/migration boundary."""
    if _db.backend_name() != "sqlite":
        return
    conn = connect()
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.commit()
    finally:
        conn.close()


def columns_of(entity: str) -> List[str]:
    return COLUMNS.get(str(entity), [])


def _q(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


def _row_to_dict(row: Any) -> Dict[str, Any]:
    if isinstance(row, sqlite3.Row):
        return {key: row[key] for key in row.keys()}
    if isinstance(row, dict):
        return dict(row)
    mapping = getattr(row, "_mapping", None)
    if mapping is not None:
        return dict(mapping)
    return dict(row)


def _insert(entity: str, payload: Dict[str, Any], tenant_id: str) -> int:
    columns = [c for c in columns_of(entity) if c in payload]
    columns.append("tenant_id")
    values = [payload[c] for c in columns[:-1]] + [tenant_id]
    placeholders = ", ".join("?" for _ in values)
    sql = "INSERT INTO %s (%s) VALUES (%s)" % (
        _q(entity), ", ".join(_q(c) for c in columns), placeholders,
    )
    if _db.backend_name() == "sqlite":
        conn = connect()
        try:
            cur = conn.execute(sql, values)
            conn.commit()
            return int(cur.lastrowid)
        finally:
            conn.close()
    from sqlalchemy import text

    conn = connect()
    try:
        result = conn.execute(text(sql), dict(zip(columns, values)))
        conn.commit()
        rowid = result.lastrowid
        if rowid is None:
            rowid = conn.execute(
                text("SELECT lastval()")
            ).scalar()
        return int(rowid)
    finally:
        conn.close()


def save(entity: str, record: Dict[str, Any], tenant_id: str, **_: Any) -> Dict[str, Any]:
    """Insert one record for the tenant and return the stored row."""
    if not isinstance(record, dict):
        raise TypeError("record must be a mapping")
    payload = {k: v for k, v in record.items() if k in columns_of(entity)}
    rowid = _insert(entity, payload, tenant_id)
    stored = get(entity, rowid, tenant_id=tenant_id)
    if stored is None:
        stored = {**payload, "tenant_id": tenant_id, "id": rowid}
    return stored


def get(entity: str, record_id: Any, tenant_id: str, **_: Any) -> Optional[Dict[str, Any]]:
    sql = "SELECT * FROM %s WHERE id = ? AND tenant_id = ?" % _q(entity)
    if _db.backend_name() == "sqlite":
        conn = connect()
        try:
            row = conn.execute(sql, (record_id, tenant_id)).fetchone()
        finally:
            conn.close()
        return _row_to_dict(row) if row is not None else None
    from sqlalchemy import text

    conn = connect()
    try:
        row = conn.execute(text(sql), {"id": record_id, "tenant_id": tenant_id}).fetchone()
    finally:
        conn.close()
    return _row_to_dict(row) if row is not None else None


def list_all(entity: str, tenant_id: str, **_: Any) -> List[Dict[str, Any]]:
    sql = "SELECT * FROM %s WHERE tenant_id = ? ORDER BY id" % _q(entity)
    if _db.backend_name() == "sqlite":
        conn = connect()
        try:
            rows = conn.execute(sql, (tenant_id,)).fetchall()
        finally:
            conn.close()
        return [_row_to_dict(row) for row in rows]
    from sqlalchemy import text

    conn = connect()
    try:
        rows = conn.execute(text(sql), {"tenant_id": tenant_id}).fetchall()
    finally:
        conn.close()
    return [_row_to_dict(row) for row in rows]


def update(entity: str, record_id: Any, record: Dict[str, Any], tenant_id: str, **_: Any) -> Optional[Dict[str, Any]]:
    payload = {k: v for k, v in record.items() if k in columns_of(entity)}
    if not payload:
        return get(entity, record_id, tenant_id=tenant_id)
    assignments = ", ".join("%s = :v%d" % (_q(c), i) for i, c in enumerate(payload))
    values = list(payload.values()) + [record_id, tenant_id]
    sql = "UPDATE %s SET %s WHERE id = ? AND tenant_id = ?" % (_q(entity), assignments)
    if _db.backend_name() == "sqlite":
        conn = connect()
        try:
            conn.execute(sql, values)
            conn.commit()
        finally:
            conn.close()
    else:
        from sqlalchemy import text

        params = {"v%d" % i: value for i, value in enumerate(payload.values())}
        params.update({"rid": record_id, "tenant_id": tenant_id})
        pg_sql = "UPDATE %s SET %s WHERE id = :rid AND tenant_id = :tenant_id" % (
            _q(entity), assignments,
        )
        conn = connect()
        try:
            conn.execute(text(pg_sql), params)
            conn.commit()
        finally:
            conn.close()
    return get(entity, record_id, tenant_id=tenant_id)


def delete(entity: str, record_id: Any, tenant_id: str, **_: Any) -> bool:
    sql = "DELETE FROM %s WHERE id = ? AND tenant_id = ?" % _q(entity)
    if _db.backend_name() == "sqlite":
        conn = connect()
        try:
            cur = conn.execute(sql, (record_id, tenant_id))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()
    from sqlalchemy import text

    conn = connect()
    try:
        result = conn.execute(text(sql), {"id": record_id, "tenant_id": tenant_id})
        conn.commit()
        return bool(result.rowcount)
    finally:
        conn.close()


def query(entity: str, tenant_id: str, where: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    rows = list_all(entity, tenant_id=tenant_id)
    if not where:
        return rows
    return [row for row in rows if all(row.get(k) == v for k, v in where.items())]


def all_entities() -> Iterable[str]:
    return COLUMNS.keys()
