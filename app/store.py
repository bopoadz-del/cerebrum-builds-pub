"""SQLite/Postgres record store over the declared schema.

Schema belongs to alembic: this module never creates a table. Every
connection comes from ``app.db`` so a deployment cannot disagree with itself
about which database is live. Rows are tenant-scoped on every read and every
write: a tenant never sees another tenant's record, and ``get`` answers
``None`` (the route turns that into 404) rather than leaking existence.
"""

from __future__ import annotations

import os
import re
import threading
from pathlib import Path
from typing import Any, Iterable

from app import db
from app.models import jsonable

SQLITE_BUSY_TIMEOUT_MS = db.sqlite_busy_timeout_ms()
FASTAPI_SYNC_THREADPOOL = int(os.getenv("FASTAPI_SYNC_THREADPOOL", "40"))

_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

_COLUMNS: dict[str, list[str]] = {}
_COLUMNS_LOCK = threading.Lock()

#: entity -> declared columns (id, tenant_id and the capability's fields).
COLUMNS: dict[str, list[str]] = _COLUMNS


def db_path() -> Path:
    """The SQLite file the platform writes (Postgres ignores this path)."""
    return db.sqlite_path()


def tenant_column() -> str:
    return "tenant_id"


def _table(entity: str) -> str:
    if not _IDENT.match(str(entity or "")):
        raise ValueError(f"invalid entity name: {entity!r}")
    return str(entity)


def connect() -> Any:
    return db.connect()


def _columns(conn: Any, entity: str) -> list[str]:
    table = _table(entity)
    with _COLUMNS_LOCK:
        cached = _COLUMNS.get(table)
    if cached is not None:
        return cached
    if db.is_sqlite(conn):
        found = db.rows(conn, f'PRAGMA table_info("{table}")')
        names = [str(row["name"]) for row in found]
    else:  # pragma: no cover - postgres deployment path
        found = db.rows(
            conn,
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = %s ORDER BY ordinal_position",
            (table,),
        )
        names = [str(row["column_name"]) for row in found]
    with _COLUMNS_LOCK:
        _COLUMNS[table] = names
    return names


def _insert(conn: Any, table: str, payload: dict[str, Any], tenant_id: str) -> int:
    columns = _columns(conn, table)
    values = {"tenant_id": tenant_id}
    for key, value in payload.items():
        if key in columns and key not in ("id", "tenant_id"):
            values[key] = jsonable(value)
    names = [c for c in columns if c in values]
    placeholders = ", ".join("%s" if not db.is_sqlite(conn) else "?" for _ in names)
    sql = 'INSERT INTO "%s" (%s) VALUES (%s)' % (
        table,
        ", ".join('"%s"' % c for c in names),
        placeholders,
    )
    result = conn.execute(sql, tuple(values[c] for c in names))
    if db.is_sqlite(conn):
        row_id = int(result.lastrowid)
    else:  # pragma: no cover
        row_id = int(db.rows(conn, "SELECT lastval() AS id")[0]["id"])
    conn.commit()
    return row_id


def _where_id(conn: Any, record_id: int) -> str:
    return "%s" if not db.is_sqlite(conn) else "?"


def save(entity: str, record: dict[str, Any], tenant_id: str) -> dict[str, Any]:
    """Persist one record for ``tenant_id`` and return it with its id."""
    if not tenant_id:
        raise ValueError("tenant_id is required")
    if not isinstance(record, dict):
        raise ValueError("record must be an object")
    table = _table(entity)
    conn = connect()
    try:
        row_id = _insert(conn, table, record, str(tenant_id))
        stored = get(entity, row_id, tenant_id=str(tenant_id))
        if stored is None:  # pragma: no cover - insert then read must see it
            raise RuntimeError(f"record {row_id} vanished after insert")
        return stored
    finally:
        conn.close()


def get(entity: str, record_id: int, tenant_id: str) -> dict[str, Any] | None:
    if not tenant_id:
        raise ValueError("tenant_id is required")
    table = _table(entity)
    marker = _where_id(None, record_id)  # placeholder style per backend
    conn = connect()
    try:
        marker = "?" if db.is_sqlite(conn) else "%s"
        found = db.rows(
            conn,
            'SELECT * FROM "%s" WHERE id = %s AND tenant_id = %s' % (table, marker, marker),
            (int(record_id), str(tenant_id)),
        )
    finally:
        conn.close()
    return found[0] if found else None


def list_all(entity: str, tenant_id: str) -> list[dict[str, Any]]:
    if not tenant_id:
        raise ValueError("tenant_id is required")
    table = _table(entity)
    conn = connect()
    try:
        marker = "?" if db.is_sqlite(conn) else "%s"
        found = db.rows(
            conn,
            'SELECT * FROM "%s" WHERE tenant_id = %s ORDER BY id' % (table, marker),
            (str(tenant_id),),
        )
    finally:
        conn.close()
    return found


def update(
    entity: str, record_id: int, record: dict[str, Any], tenant_id: str
) -> dict[str, Any] | None:
    table = _table(entity)
    conn = connect()
    try:
        columns = _columns(conn, table)
        values = {
            key: jsonable(value)
            for key, value in (record or {}).items()
            if key in columns and key not in ("id", "tenant_id")
        }
        if not values:
            return get(entity, record_id, tenant_id=tenant_id)
        marker = "?" if db.is_sqlite(conn) else "%s"
        assignments = ", ".join('"%s" = %s' % (c, marker) for c in values)
        params: list[Any] = list(values.values())
        params.extend([int(record_id), str(tenant_id)])
        conn.execute(
            'UPDATE "%s" SET %s WHERE id = %s AND tenant_id = %s'
            % (table, assignments, marker, marker),
            tuple(params),
        )
        conn.commit()
    finally:
        conn.close()
    return get(entity, record_id, tenant_id=tenant_id)


def delete(entity: str, record_id: int, tenant_id: str) -> bool:
    table = _table(entity)
    conn = connect()
    try:
        marker = "?" if db.is_sqlite(conn) else "%s"
        cursor = conn.execute(
            'DELETE FROM "%s" WHERE id = %s AND tenant_id = %s' % (table, marker, marker),
            (int(record_id), str(tenant_id)),
        )
        conn.commit()
        return bool(cursor.rowcount)
    finally:
        conn.close()


def query(
    entity: str, tenant_id: str, where: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    """Tenant-scoped rows filtered by equality on declared columns."""
    rows = list_all(entity, tenant_id)
    if not where:
        return rows
    return [row for row in rows if all(row.get(k) == v for k, v in where.items())]


def count(entity: str, tenant_id: str) -> int:
    return len(list_all(entity, tenant_id))


def enable_wal() -> None:
    """Switch the SQLite file to WAL once; harmless when already WAL."""
    if db.backend_name() != "sqlite":
        return
    conn = connect()
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.commit()
    finally:
        conn.close()


def tables() -> set[str]:
    conn = connect()
    try:
        if db.is_sqlite(conn):
            found = db.rows(
                conn, "SELECT name FROM sqlite_master WHERE type='table'"
            )
        else:  # pragma: no cover
            found = db.rows(
                conn,
                "SELECT table_name AS name FROM information_schema.tables "
                "WHERE table_schema = 'public'",
            )
    finally:
        conn.close()
    return {str(row["name"]) for row in found}


def iter_values(record: dict[str, Any]) -> Iterable[Any]:
    return (record.get(k) for k in record)
