"""Tenant-scoped persistence over the database app.db selects.

Schema belongs to alembic; connect() never issues CREATE TABLE. Every
row carries its tenant_id, and every read is scoped by it.
"""

from __future__ import annotations

import json
from typing import Any, Dict, Iterable, List, Optional

from app import db as _db

STORAGE_PATH_ENV = "STORAGE_PATH"
SQLITE_BUSY_TIMEOUT_MS = _db.SQLITE_BUSY_TIMEOUT_MS
FASTAPI_SYNC_THREADPOOL = 40

_COLUMN_CACHE: Dict[str, List[str]] = {}


def db_path():
    # The one persistence root: STORAGE_PATH (read in app.db).
    return _db.sqlite_path()


def connect():
    return _db.connect()


def _close(conn) -> None:
    try:
        conn.close()
    except Exception:
        pass


def _model_columns() -> Dict[str, List[str]]:
    if not _COLUMN_CACHE:
        from app import models as _models

        for capability, cls in _models.MODELS.items():
            _COLUMN_CACHE[str(capability)] = list(getattr(cls, "FIELDS", []) or [])
    return _COLUMN_CACHE


def columns_for(entity: str) -> List[str]:
    model_columns = _model_columns()
    if entity not in model_columns:
        raise KeyError("unknown entity: " + str(entity))
    return list(model_columns[entity])


def _encode(value: Any) -> str:
    return json.dumps(value, default=str, sort_keys=True)


def _decode(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (dict, list, int, float, bool)):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return value


def _row_to_dict(row, columns: Iterable[str]) -> Dict[str, Any]:
    if row is None:
        return {}
    if hasattr(row, "keys"):
        getter = lambda name: row[name]  # noqa: E731
    else:
        getter = lambda name: None  # noqa: E731
    record: Dict[str, Any] = {"id": int(getter("id")), "tenant_id": getter("tenant_id")}
    for name in columns:
        record[name] = _decode(getter(name))
    return record


def _sqlite_insert(entity: str, columns: List[str], tenant_id: str, record: Dict[str, Any]):
    conn = connect()
    try:
        names = ["tenant_id", *columns]
        placeholders = ",".join("?" for _ in names)
        statement = 'INSERT INTO "%s" (%s) VALUES (%s)' % (
            entity.replace('"', ""),
            ",".join('"%s"' % n.replace('"', "") for n in names),
            placeholders,
        )
        values = [tenant_id, *[_encode(record.get(name)) for name in columns]]
        cursor = conn.execute(statement, values)
        conn.commit()
        return int(cursor.lastrowid)
    finally:
        _close(conn)


def _pg_execute(statement: str, params: Dict[str, Any]):
    conn = connect()
    try:
        result = conn.execute(_db.sql_text(statement), params)
        conn.commit()
        return result
    finally:
        _close(conn)


def save(entity: str, record: Dict[str, Any], tenant_id: str) -> Dict[str, Any]:
    if not tenant_id:
        raise ValueError("tenant_id is required")
    columns = columns_for(entity)
    if _db.backend_name() == "sqlite":
        record_id = _sqlite_insert(entity, columns, tenant_id, record)
    else:
        names = ["tenant_id", *columns]
        params = {"tenant_id": tenant_id}
        params.update({name: _encode(record.get(name)) for name in columns})
        marks = ", ".join(":" + name for name in names)
        quoted = ", ".join('"' + name + '"' for name in names)
        statement = 'INSERT INTO "%s" (%s) VALUES (%s) RETURNING id' % (entity, quoted, marks)
        result = _pg_execute(statement, params)
        record_id = int(result.scalar_one())
    return get(entity, record_id, tenant_id=tenant_id) or {}


def get(entity: str, record_id: int, tenant_id: str) -> Optional[Dict[str, Any]]:
    columns = columns_for(entity)
    if _db.backend_name() == "sqlite":
        conn = connect()
        try:
            row = conn.execute(
                'SELECT * FROM "%s" WHERE id = ? AND tenant_id = ?' % entity,
                [int(record_id), tenant_id],
            ).fetchone()
        finally:
            _close(conn)
        return _row_to_dict(row, columns) if row is not None else None
    result = _pg_execute(
        'SELECT * FROM "%s" WHERE id = :id AND tenant_id = :tenant_id' % entity,
        {"id": int(record_id), "tenant_id": tenant_id},
    )
    row = result.mappings().first()
    return _row_to_dict(row, columns) if row is not None else None


def list_all(entity: str, tenant_id: str) -> List[Dict[str, Any]]:
    columns = columns_for(entity)
    if _db.backend_name() == "sqlite":
        conn = connect()
        try:
            rows = conn.execute(
                'SELECT * FROM "%s" WHERE tenant_id = ? ORDER BY id' % entity,
                [tenant_id],
            ).fetchall()
        finally:
            _close(conn)
        return [_row_to_dict(row, columns) for row in rows]
    result = _pg_execute(
        'SELECT * FROM "%s" WHERE tenant_id = :tenant_id ORDER BY id' % entity,
        {"tenant_id": tenant_id},
    )
    return [_row_to_dict(row, columns) for row in result.mappings().all()]


def query(entity: str, tenant_id: str, **filters: Any) -> List[Dict[str, Any]]:
    """Rows for one tenant matching equality filters on declared columns."""
    columns = columns_for(entity)
    unknown = [name for name in filters if name not in columns]
    if unknown:
        raise KeyError("unknown column(s): " + ", ".join(sorted(unknown)))
    rows = list_all(entity, tenant_id=tenant_id)
    return [
        row
        for row in rows
        if all(str(row.get(name)) == str(value) for name, value in filters.items())
    ]


def update(entity: str, record_id: int, record: Dict[str, Any], tenant_id: str):
    columns = columns_for(entity)
    if _db.backend_name() == "sqlite":
        assignments = ", ".join('"%s" = ?' % name for name in columns)
        values = [_encode(record.get(name)) for name in columns]
        conn = connect()
        try:
            cursor = conn.execute(
                'UPDATE "%s" SET %s WHERE id = ? AND tenant_id = ?' % (entity, assignments),
                [*values, int(record_id), tenant_id],
            )
            conn.commit()
            changed = cursor.rowcount
        finally:
            _close(conn)
    else:
        assignments = ", ".join('"%s" = :%s' % (name, name) for name in columns)
        params = {name: _encode(record.get(name)) for name in columns}
        params.update({"id": int(record_id), "tenant_id": tenant_id})
        result = _pg_execute(
            'UPDATE "%s" SET %s WHERE id = :id AND tenant_id = :tenant_id' % (entity, assignments),
            params,
        )
        changed = result.rowcount
    return get(entity, record_id, tenant_id=tenant_id) if changed else None


def delete(entity: str, record_id: int, tenant_id: str) -> bool:
    columns_for(entity)
    if _db.backend_name() == "sqlite":
        conn = connect()
        try:
            cursor = conn.execute(
                'DELETE FROM "%s" WHERE id = ? AND tenant_id = ?' % entity,
                [int(record_id), tenant_id],
            )
            conn.commit()
            return cursor.rowcount > 0
        finally:
            _close(conn)
    result = _pg_execute(
        'DELETE FROM "%s" WHERE id = :id AND tenant_id = :tenant_id' % entity,
        {"id": int(record_id), "tenant_id": tenant_id},
    )
    return bool(result.rowcount)


def enable_wal() -> None:
    if _db.backend_name() != "sqlite":
        return
    conn = connect()
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.commit()
    finally:
        _close(conn)
