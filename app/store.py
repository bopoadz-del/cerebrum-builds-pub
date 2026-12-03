"""Tenant-scoped persistence over the database chosen by :mod:`app.db`.

Schema belongs to Alembic: ``connect()`` never issues CREATE TABLE. Every
value is a bound parameter; column and ORDER BY names are taken from the
declared schema of the entity, never from caller text.
"""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional

from app import db as _db

SQLITE_BUSY_TIMEOUT_MS = _db.SQLITE_BUSY_TIMEOUT_MS
FASTAPI_SYNC_THREADPOOL = 40

_WRITE_LOCK = threading.Lock()
_RESERVED_COLUMNS = ("id", "tenant_id")


def db_path():
    return _db.sqlite_path()


def connect():
    return _db.connect()


def enable_wal() -> None:
    """Set WAL once on the SQLite file (the boot path may call this)."""
    if _db.backend_name() != "sqlite":
        return
    conn = connect()
    try:
        conn.execute("PRAGMA journal_mode = WAL")
    finally:
        conn.close()


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


_COLUMN_CACHE: Dict[tuple, List[str]] = {}


def _schema_key(entity: str) -> tuple:
    backend = _db.backend_name()
    where = _db.database_url() if backend == "postgres" else str(_db.sqlite_path())
    return (backend, where, entity)


def clear_column_cache() -> None:
    """Drop cached column lists (schema may have moved to a new revision)."""
    _COLUMN_CACHE.clear()


def _columns(conn, entity: str) -> List[str]:
    key = _schema_key(entity)
    cached = _COLUMN_CACHE.get(key)
    if cached is not None:
        return list(cached)
    if _db.backend_name() == "postgres":
        rows = conn.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = ? ORDER BY ordinal_position",
            (entity,),
        ).fetchall()
        names = [str(r[0]) for r in rows]
    else:
        rows = conn.execute('PRAGMA table_info("%s")' % _safe_identifier(entity)).fetchall()
        names = [str(r[1]) for r in rows]
    if names:  # an absent table is not cached: it may be created later
        _COLUMN_CACHE[key] = list(names)
    return names


def _safe_identifier(name: str) -> str:
    text = str(name)
    if not text or not all(ch.isalnum() or ch == "_" for ch in text):
        raise ValueError("invalid entity/column name: %r" % (name,))
    return text


def _encode(value: Any) -> Any:
    if isinstance(value, (list, dict, tuple)):
        return json.dumps(value, sort_keys=True, default=str)
    if isinstance(value, bool):
        return 1 if value else 0
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def _decode(value: Any) -> Any:
    # Lists are stored as JSON arrays and read back as lists. A TEXT column
    # holding a JSON document (an exported certificate, a status trail that
    # is already text) is left exactly as the product wrote it.
    if isinstance(value, str) and value[:1] == "[":
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


def _boolean_columns(entity: str) -> set:
    try:
        import typing

        from app.models import MODELS

        cls = MODELS.get(entity)
        if cls is None:
            return set()
        hints = typing.get_type_hints(cls)
        return {name for name in cls.FIELDS if hints.get(name) is bool}
    except Exception:
        return set()


def _row_dict(row: Any, columns: Iterable[str], entity: str = "") -> Dict[str, Any]:
    if row is None:
        return {}
    try:
        data = dict(row)
    except (TypeError, ValueError):
        data = {name: row[i] for i, name in enumerate(columns)}
    decoded = {key: _decode(value) for key, value in data.items()}
    for key in _boolean_columns(entity):
        if key in decoded and decoded[key] in (0, 1):
            decoded[key] = bool(decoded[key])
    return decoded


def _select_one(conn, entity: str, record_id: int, tenant_id: str) -> Optional[Dict[str, Any]]:
    table = _safe_identifier(entity)
    rows = conn.execute(
        'SELECT * FROM "%s" WHERE id = ? AND tenant_id = ?' % table,
        (record_id, tenant_id),
    ).fetchall()
    if not rows:
        return None
    return _row_dict(rows[0], _columns(conn, entity), entity)


def save(entity: str, record: Dict[str, Any], tenant_id: str) -> Dict[str, Any]:
    """Insert one record for one tenant and return the stored row."""
    table = _safe_identifier(entity)
    if not tenant_id:
        raise ValueError("tenant_id is required")
    with _WRITE_LOCK:
        conn = connect()
        try:
            columns = _columns(conn, entity)
            payload = {
                key: _encode(value)
                for key, value in dict(record or {}).items()
                if key in columns and key not in _RESERVED_COLUMNS
            }
            payload["tenant_id"] = tenant_id
            if "created_at" in columns and not payload.get("created_at"):
                payload["created_at"] = _now()
            names = list(payload)
            placeholders = ", ".join("?" for _ in names)
            quoted = ", ".join('"%s"' % _safe_identifier(name) for name in names)
            cursor = conn.execute(
                'INSERT INTO "%s" (%s) VALUES (%s)' % (table, quoted, placeholders),
                tuple(payload[name] for name in names),
            )
            record_id = getattr(cursor, "lastrowid", None)
            if record_id is None:
                row = conn.execute(
                    'SELECT * FROM "%s" WHERE tenant_id = ? ORDER BY id DESC LIMIT 1'
                    % table,
                    (tenant_id,),
                ).fetchall()
                record_id = row[0]["id"] if row else None
            conn.commit()
            stored = _select_one(conn, entity, int(record_id), tenant_id)
            return stored or {}
        finally:
            conn.close()


def get(entity: str, record_id: int, tenant_id: str) -> Optional[Dict[str, Any]]:
    conn = connect()
    try:
        return _select_one(conn, entity, int(record_id), tenant_id)
    finally:
        conn.close()


def list_all(entity: str, tenant_id: str) -> List[Dict[str, Any]]:
    table = _safe_identifier(entity)
    conn = connect()
    try:
        rows = conn.execute(
            'SELECT * FROM "%s" WHERE tenant_id = ? ORDER BY id' % table,
            (tenant_id,),
        ).fetchall()
        return [_row_dict(row, _columns(conn, entity), entity) for row in rows]
    finally:
        conn.close()


def query(
    entity: str,
    tenant_id: str,
    where: Optional[str] = None,
    params: Iterable[Any] = (),
    order_by: Optional[str] = None,
    limit: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """A filtered read built from declared columns only."""
    table = _safe_identifier(entity)
    conn = connect()
    try:
        columns = _columns(conn, entity)
        sql = 'SELECT * FROM "%s" WHERE tenant_id = ?' % table
        bound: List[Any] = [tenant_id]
        if where:
            # The caller supplies column names; each must be declared.
            for token in _column_tokens(where):
                if token not in columns:
                    raise ValueError("unknown column in where: %r" % (token,))
            sql += " AND (" + where + ")"
            bound.extend(params)
        if order_by:
            direction = "ASC"
            name = order_by.strip()
            if name.lower().endswith(" desc"):
                direction, name = "DESC", name[:-5].strip()
            elif name.lower().endswith(" asc"):
                name = name[:-4].strip()
            if name not in columns:
                raise ValueError("unknown order_by column: %r" % (order_by,))
            sql += ' ORDER BY "%s" %s' % (_safe_identifier(name), direction)
        else:
            sql += " ORDER BY id"
        if limit is not None:
            sql += " LIMIT ?"
            bound.append(int(limit))
        rows = conn.execute(sql, tuple(bound)).fetchall()
        return [_row_dict(row, columns, entity) for row in rows]
    finally:
        conn.close()


def _column_tokens(clause: str) -> List[str]:
    import re

    return [m.group(0) for m in re.finditer(r"[A-Za-z_][A-Za-z0-9_]*", clause or "")]


def update(entity: str, record_id: int, record: Dict[str, Any], tenant_id: str) -> Optional[Dict[str, Any]]:
    table = _safe_identifier(entity)
    with _WRITE_LOCK:
        conn = connect()
        try:
            columns = _columns(conn, entity)
            payload = {
                key: _encode(value)
                for key, value in dict(record or {}).items()
                if key in columns and key not in _RESERVED_COLUMNS and key != "created_at"
            }
            if not payload:
                return _select_one(conn, entity, int(record_id), tenant_id)
            assignments = ", ".join('"%s" = ?' % _safe_identifier(name) for name in payload)
            bound = tuple(payload[name] for name in payload) + (int(record_id), tenant_id)
            conn.execute(
                'UPDATE "%s" SET %s WHERE id = ? AND tenant_id = ?' % (table, assignments),
                bound,
            )
            conn.commit()
            return _select_one(conn, entity, int(record_id), tenant_id)
        finally:
            conn.close()


def delete(entity: str, record_id: int, tenant_id: str) -> bool:
    table = _safe_identifier(entity)
    with _WRITE_LOCK:
        conn = connect()
        try:
            cursor = conn.execute(
                'DELETE FROM "%s" WHERE id = ? AND tenant_id = ?' % table,
                (int(record_id), tenant_id),
            )
            conn.commit()
            return bool(getattr(cursor, "rowcount", 0))
        finally:
            conn.close()
