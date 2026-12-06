"""Tenant-scoped persistence over the backend app.db selects.

Schema belongs to Alembic (``alembic/versions/0001_baseline.py``); this module
never issues CREATE TABLE. Every domain table has the shape
``(id INTEGER PRIMARY KEY, tenant_id TEXT NOT NULL, data TEXT NOT NULL)`` and
carries the whole record as deterministic JSON, so one store serves every
capability without a second schema.

Tenant scoping is mandatory: save/get/list_all/update/delete all take an
explicit ``tenant_id``. A record belonging to another tenant is invisible.
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, Iterable, List, Optional

from app import db

SQLITE_BUSY_TIMEOUT_MS = 30000
FASTAPI_SYNC_THREADPOOL = 40
POOL_CAPACITY = 15

_SAFE_ENTITY = re.compile(r"^[a-z][a-z0-9_]*$")


def _entity_name(entity: str) -> str:
    name = str(entity or "").strip()
    if not _SAFE_ENTITY.match(name):
        raise ValueError(f"invalid entity name: {entity!r}")
    return name


def db_path():
    return db.sqlite_path()


COLUMNS: Dict[str, List[str]] = {
    name: ["id", "tenant_id", "data"]
    for name in (
        "product_core",
        "audit",
        "auth",
        "code",
        "config",
        "database",
        "email",
        "image",
        "notification",
        "webhook",
        "work_queue",
        "idempotency",
        "lifecycle_audit",
    )
}


def connect():
    return db.connect()


def _close(conn: Any) -> None:
    try:
        conn.close()
    except Exception:
        pass


def _is_sqlite() -> bool:
    return db.backend_name() == "sqlite"


def _ph(count: int) -> str:
    return ", ".join("?" if _is_sqlite() else "%s" for _ in range(count))


def _execute(conn: Any, sql: str, params: Iterable[Any] = ()) -> Any:
    if _is_sqlite():
        return conn.execute(sql, tuple(params))
    from sqlalchemy import text

    bound = params if isinstance(params, dict) else tuple(params)
    return conn.execute(text(sql), bound)


def _decode(row: Any) -> Optional[Dict[str, Any]]:
    if row is None:
        return None
    values = tuple(row)
    record_id = values[0]
    tenant_id = values[1]
    raw = values[2]
    try:
        data = json.loads(raw) if isinstance(raw, (str, bytes, bytearray)) else dict(raw or {})
    except (TypeError, ValueError):
        data = {}
    out = dict(data)
    out["id"] = record_id
    out["tenant_id"] = tenant_id
    return out


def save(entity: str, record: Dict[str, Any], tenant_id: str) -> Dict[str, Any]:
    name = _entity_name(entity)
    tenant = str(tenant_id or "")
    if not tenant:
        raise ValueError("tenant_id is required")
    clean = {k: v for k, v in dict(record or {}).items() if k not in ("id", "tenant_id")}
    payload = json.dumps(clean, sort_keys=True, default=str)
    conn = connect()
    try:
        if _is_sqlite():
            cur = conn.execute(
                f'INSERT INTO "{name}" (tenant_id, data) VALUES (?, ?)',
                (tenant, payload),
            )
            conn.commit()
            record_id = cur.lastrowid
        else:
            row = _execute(
                conn,
                f'INSERT INTO "{name}" (tenant_id, data) VALUES (:tenant_id, :data) RETURNING id',
                {"tenant_id": tenant, "data": payload},
            ).fetchone()
            conn.commit()
            record_id = row[0]
        stored = _execute(
            conn,
            f'SELECT id, tenant_id, data FROM "{name}" WHERE id = ? AND tenant_id = ?'
            if _is_sqlite()
            else f'SELECT id, tenant_id, data FROM "{name}" WHERE id = :id AND tenant_id = :tenant_id',
            (record_id, tenant) if _is_sqlite() else {"id": record_id, "tenant_id": tenant},
        ).fetchone()
        decoded = _decode(stored)
        if decoded is None:
            raise RuntimeError("saved row could not be read back")
        return decoded
    finally:
        _close(conn)


def get(entity: str, record_id: int, tenant_id: str) -> Optional[Dict[str, Any]]:
    name = _entity_name(entity)
    return _get_with_conn(name, record_id, str(tenant_id or ""), connect())


def _get_with_conn(name: str, record_id: int, tenant: str, conn: Any) -> Optional[Dict[str, Any]]:
    try:
        if _is_sqlite():
            row = conn.execute(
                f'SELECT id, tenant_id, data FROM "{name}" WHERE id = ? AND tenant_id = ?',
                (int(record_id), tenant),
            ).fetchone()
        else:
            row = _execute(
                conn,
                f'SELECT id, tenant_id, data FROM "{name}" WHERE id = :id AND tenant_id = :tenant_id',
                {"id": int(record_id), "tenant_id": tenant},
            ).fetchone()
        return _decode(row)
    finally:
        _close(conn)


def list_all(entity: str, tenant_id: str) -> List[Dict[str, Any]]:
    name = _entity_name(entity)
    conn = connect()
    try:
        if _is_sqlite():
            rows = conn.execute(
                f'SELECT id, tenant_id, data FROM "{name}" WHERE tenant_id = ? ORDER BY id',
                (str(tenant_id or ""),),
            ).fetchall()
        else:
            rows = _execute(
                conn,
                f'SELECT id, tenant_id, data FROM "{name}" WHERE tenant_id = :tenant_id ORDER BY id',
                {"tenant_id": str(tenant_id or "")},
            ).fetchall()
        return [rec for rec in (_decode(row) for row in rows) if rec is not None]
    finally:
        _close(conn)


def update(entity: str, record_id: int, record: Dict[str, Any], tenant_id: str) -> Optional[Dict[str, Any]]:
    name = _entity_name(entity)
    current = get(name, record_id, tenant_id)
    if current is None:
        return None
    merged = dict(current)
    merged.update({k: v for k, v in dict(record or {}).items() if k not in ("id", "tenant_id")})
    merged.pop("id", None)
    merged.pop("tenant_id", None)
    payload = json.dumps(merged, sort_keys=True, default=str)
    conn = connect()
    try:
        if _is_sqlite():
            conn.execute(
                f'UPDATE "{name}" SET data = ? WHERE id = ? AND tenant_id = ?',
                (payload, int(record_id), str(tenant_id or "")),
            )
            conn.commit()
        else:
            _execute(
                conn,
                f'UPDATE "{name}" SET data = :data WHERE id = :id AND tenant_id = :tenant_id',
                {"data": payload, "id": int(record_id), "tenant_id": str(tenant_id or "")},
            )
            conn.commit()
    finally:
        _close(conn)
    return get(name, record_id, tenant_id)


def delete(entity: str, record_id: int, tenant_id: str) -> bool:
    name = _entity_name(entity)
    conn = connect()
    try:
        if _is_sqlite():
            cur = conn.execute(
                f'DELETE FROM "{name}" WHERE id = ? AND tenant_id = ?',
                (int(record_id), str(tenant_id or "")),
            )
            conn.commit()
            return cur.rowcount > 0
        res = _execute(
            conn,
            f'DELETE FROM "{name}" WHERE id = :id AND tenant_id = :tenant_id',
            {"id": int(record_id), "tenant_id": str(tenant_id or "")},
        )
        conn.commit()
        return bool(getattr(res, "rowcount", 0))
    finally:
        _close(conn)


def query(entity: str, filters: Optional[Dict[str, Any]] = None, tenant_id: str = "") -> List[Dict[str, Any]]:
    rows = list_all(entity, tenant_id)
    wanted = dict(filters or {})
    return [row for row in rows if all(row.get(k) == v for k, v in wanted.items())]
