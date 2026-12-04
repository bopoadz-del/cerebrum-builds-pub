"""SQLite/Postgres store for the Stock List platform.

Connections come from app.db (one place decides the backend); this module
does not open a database of its own. Schema belongs to Alembic, never to
connect(): a bare connection creates no table.

Every row carries ``tenant_id``. Reads and writes are always tenant-scoped:
a record belonging to another tenant is invisible here, which the HTTP layer
turns into a 404 rather than a 403.
"""

from __future__ import annotations

import json
import os
from typing import Any, Dict, Iterable, List, Optional

from app import db

SQLITE_BUSY_TIMEOUT_MS = db.SQLITE_BUSY_TIMEOUT_MS
FASTAPI_SYNC_THREADPOOL = 20

DEFAULT_TENANT = "local"

_INTERNAL_COLUMNS: Dict[str, List[str]] = {
    "work_queue": [
        "capability_id",
        "payload",
        "status",
        "result",
        "idempotency_key",
        "created_at",
        "updated_at",
    ],
    "idempotency": ["key", "entity", "record_id", "created_at"],
    "lifecycle_audit": ["event", "created_at"],
}

_JSON_FIELDS = {
    "work_queue": {"payload", "result"},
}


def _model_columns() -> Dict[str, List[str]]:
    from app.models import MODELS

    return {cap: list(cls.FIELDS) for cap, cls in MODELS.items()}


COLUMNS: Dict[str, List[str]] = {**_model_columns(), **_INTERNAL_COLUMNS}


def _quote(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


def _known_columns(entity: str) -> List[str]:
    if entity not in COLUMNS:
        raise KeyError("unknown entity: %s" % entity)
    return list(COLUMNS[entity])


def _encode(entity: str, values: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(values)
    for name in _JSON_FIELDS.get(entity, set()):
        if name in out and out[name] is not None and not isinstance(out[name], str):
            out[name] = json.dumps(out[name], sort_keys=True, default=str)
    return out


def _decode(entity: str, row: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(row)
    for name in _JSON_FIELDS.get(entity, set()):
        raw = out.get(name)
        if isinstance(raw, str) and raw:
            try:
                out[name] = json.loads(raw)
            except (TypeError, ValueError):
                pass
    return out


def _is_postgres() -> bool:
    return db.backend_name() == "postgres"


def _rows(result) -> List[Dict[str, Any]]:
    if _is_postgres():
        return [dict(row) for row in result.mappings()]
    return [dict(row) for row in result.fetchall()]


def connect():
    return db.connect()


def enable_wal() -> Optional[str]:
    """Switch the SQLite file to WAL once (the boot path calls this)."""
    if _is_postgres():
        return None
    conn = connect()
    try:
        row = conn.execute("PRAGMA journal_mode=WAL").fetchone()
        conn.commit()
        return str(row[0]) if row else None
    finally:
        conn.close()


def _filter_values(entity: str, record: Dict[str, Any]) -> Dict[str, Any]:
    cols = _known_columns(entity)
    values = _encode(entity, {c: record.get(c) for c in cols})
    return values


def save(entity: str, record: Dict[str, Any], tenant_id: Optional[str] = None) -> Dict[str, Any]:
    tenant = str(tenant_id or DEFAULT_TENANT)
    values = _filter_values(entity, record or {})
    cols = _known_columns(entity)
    if _is_postgres():
        from sqlalchemy import text

        names = ["tenant_id"] + cols
        params = {"tenant_id": tenant, **{c: values.get(c) for c in cols}}
        placeholders = ", ".join(":" + n for n in names)
        # nosec B608 -- table/columns come from COLUMNS, values are bound params.
        sql = "INSERT INTO %s (%s) VALUES (%s) RETURNING id" % (
            _quote(entity),
            ", ".join(_quote(n) for n in names),
            placeholders,
        )
        conn = connect()
        try:
            new_id = conn.execute(text(sql), params).scalar()
            conn.commit()
        finally:
            conn.close()
    else:
        names = ["tenant_id"] + cols
        params = [tenant] + [values.get(c) for c in cols]
        # nosec B608 -- table/columns come from COLUMNS, values are bound params.
        sql = "INSERT INTO %s (%s) VALUES (%s)" % (
            _quote(entity),
            ", ".join(_quote(n) for n in names),
            ", ".join("?" for _ in names),
        )
        conn = connect()
        try:
            cur = conn.execute(sql, params)
            conn.commit()
            new_id = cur.lastrowid
        finally:
            conn.close()
    out = {"id": new_id, "tenant_id": tenant}
    out.update(values)
    return _decode(entity, out)


def get(entity: str, record_id: Any, tenant_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    _known_columns(entity)
    tenant = str(tenant_id or DEFAULT_TENANT)
    conn = connect()
    try:
        if _is_postgres():
            from sqlalchemy import text

            result = conn.execute(
                text(
                    "SELECT * FROM %s WHERE id = :id AND tenant_id = :tenant"
                    % _quote(entity)  # nosec B608 -- entity allowlisted, values bound.
                ),
                {"id": record_id, "tenant": tenant},
            )
            rows = _rows(result)
        else:
            rows = _rows(
                conn.execute(
                    # nosec B608 -- entity is allowlisted by COLUMNS; values are bound.
                    "SELECT * FROM %s WHERE id = ? AND tenant_id = ?" % _quote(entity),
                    (record_id, tenant),
                )
            )
    finally:
        conn.close()
    return _decode(entity, rows[0]) if rows else None


def list_all(entity: str, tenant_id: Optional[str] = None) -> List[Dict[str, Any]]:
    _known_columns(entity)
    tenant = str(tenant_id or DEFAULT_TENANT)
    conn = connect()
    try:
        if _is_postgres():
            from sqlalchemy import text

            result = conn.execute(
                text(
                    "SELECT * FROM %s WHERE tenant_id = :tenant ORDER BY id"
                    % _quote(entity)  # nosec B608 -- entity allowlisted, values bound.
                ),
                {"tenant": tenant},
            )
            rows = _rows(result)
        else:
            rows = _rows(
                conn.execute(
                    # nosec B608 -- entity is allowlisted by COLUMNS; values are bound.
                    "SELECT * FROM %s WHERE tenant_id = ? ORDER BY id" % _quote(entity),
                    (tenant,),
                )
            )
    finally:
        conn.close()
    return [_decode(entity, row) for row in rows]


def query(
    entity: str,
    where: Dict[str, Any],
    tenant_id: Optional[str] = None,
    limit: Optional[int] = None,
) -> List[Dict[str, Any]]:
    _known_columns(entity)
    tenant = str(tenant_id or DEFAULT_TENANT)
    clauses = ["tenant_id = :tenant"]
    params: Dict[str, Any] = {"tenant": tenant}
    for name, value in (where or {}).items():
        if name not in _known_columns(entity):
            raise KeyError("unknown column %s on %s" % (name, entity))
        # nosec B608 -- column name is allowlisted by COLUMNS; value is bound.
        clauses.append("%s = :%s" % (_quote(name), name))
        params[name] = value
    # nosec B608 -- entity/columns allowlisted; every value is bound.
    sql = "SELECT * FROM %s WHERE %s ORDER BY id" % (_quote(entity), " AND ".join(clauses))
    if limit:
        sql += " LIMIT %d" % int(limit)  # nosec B608 -- integer bound to the limit clause.
    conn = connect()
    try:
        if _is_postgres():
            from sqlalchemy import text

            rows = _rows(conn.execute(text(sql), params))
        else:
            ordered = [params[c] for c in _named_order(sql)]
            rows = _rows(conn.execute(_to_qmarks(sql), ordered))
    finally:
        conn.close()
    return [_decode(entity, row) for row in rows]


def _named_order(sql: str) -> List[str]:
    import re

    return re.findall(r":([A-Za-z_][A-Za-z0-9_]*)", sql)


def _to_qmarks(sql: str) -> str:
    import re

    return re.sub(r":[A-Za-z_][A-Za-z0-9_]*", "?", sql)


def update(
    entity: str,
    record_id: Any,
    record: Dict[str, Any],
    tenant_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    tenant = str(tenant_id or DEFAULT_TENANT)
    cols = _known_columns(entity)
    values = _encode(entity, {c: record[c] for c in cols if c in record})
    if not values:
        return get(entity, record_id, tenant)
    # nosec B608 -- column names allowlisted; every value is bound.
    assignments = ", ".join("%s = :%s" % (_quote(c), c) for c in values)
    # nosec B608 -- entity/columns allowlisted; every value is bound.
    sql = "UPDATE %s SET %s WHERE id = :id AND tenant_id = :tenant" % (
        _quote(entity),
        assignments,
    )
    params = {**values, "id": record_id, "tenant": tenant}
    conn = connect()
    try:
        if _is_postgres():
            from sqlalchemy import text

            conn.execute(text(sql), params)
        else:
            ordered = [params[c] for c in _named_order(sql)]
            conn.execute(_to_qmarks(sql), ordered)
        conn.commit()
    finally:
        conn.close()
    return get(entity, record_id, tenant)


def update_if(
    entity: str,
    record_id: Any,
    changes: Dict[str, Any],
    require: Optional[Dict[str, Any]] = None,
    tenant_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Conditional update; returns the row when the guard matched, else None."""
    tenant = str(tenant_id or DEFAULT_TENANT)
    cols = _known_columns(entity)
    values = _encode(entity, {c: changes[c] for c in cols if c in changes})
    if not values:
        return get(entity, record_id, tenant)
    assignments = ", ".join("%s = :%s" % (_quote(c), c) for c in values)
    clauses = ["id = :id", "tenant_id = :tenant"]
    params: Dict[str, Any] = {**values, "id": record_id, "tenant": tenant}
    for name, value in (require or {}).items():
        if name not in cols:
            raise KeyError("unknown column %s on %s" % (name, entity))
        # nosec B608 -- column name allowlisted; value is bound.
        clauses.append("%s = :req_%s" % (_quote(name), name))
        params["req_" + name] = value
    # nosec B608 -- entity/columns allowlisted; every value is bound.
    sql = "UPDATE %s SET %s WHERE %s" % (_quote(entity), assignments, " AND ".join(clauses))
    conn = connect()
    try:
        if _is_postgres():
            from sqlalchemy import text

            result = conn.execute(text(sql), params)
        else:
            ordered = [params[c] for c in _named_order(sql)]
            result = conn.execute(_to_qmarks(sql), ordered)
        changed = result.rowcount
        conn.commit()
    finally:
        conn.close()
    if not changed:
        return None
    return get(entity, record_id, tenant)


def delete(entity: str, record_id: Any, tenant_id: Optional[str] = None) -> bool:
    _known_columns(entity)
    tenant = str(tenant_id or DEFAULT_TENANT)
    conn = connect()
    try:
        if _is_postgres():
            from sqlalchemy import text

            result = conn.execute(
                text(
                    "DELETE FROM %s WHERE id = :id AND tenant_id = :tenant"
                    % _quote(entity)  # nosec B608 -- entity allowlisted, values bound.
                ),
                {"id": record_id, "tenant": tenant},
            )
        else:
            result = conn.execute(
                # nosec B608 -- entity is allowlisted by COLUMNS; values are bound.
                "DELETE FROM %s WHERE id = ? AND tenant_id = ?" % _quote(entity),
                (record_id, tenant),
            )
        changed = result.rowcount
        conn.commit()
    finally:
        conn.close()
    return bool(changed)


def db_path():
    """The SQLite file's path (the Factory's backup/health helpers read it)."""
    return db.sqlite_path()
