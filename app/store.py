"""Tenant-scoped persistence over the live database (STORAGE_PATH root).

The schema belongs to alembic; connect() never creates a table. Writes
go through SQLAlchemy Core statements built from the capability spec, so
values are bound parameters and identifiers come from declared columns.
"""

from __future__ import annotations

import datetime as _dt
import os
from typing import Any, Dict, List, Optional

from sqlalchemy import Column, Integer, Float, String, Table, MetaData
from sqlalchemy import delete as sa_delete, insert as sa_insert, select as sa_select, update as sa_update

from app import db
from app.models import MODELS

STORAGE_SETTING = "STORAGE_PATH"
SQLITE_BUSY_TIMEOUT_MS = 15000
FASTAPI_SYNC_THREADPOOL = 40

_META = {"id": "INTEGER", "tenant_id": "TEXT", "created_at": "TEXT", "updated_at": "TEXT"}
_METADATA = MetaData()
_TABLES: Dict[str, Table] = {}


def db_path():
    return db.sqlite_path()


def connect():
    return db.connect()


def enable_wal() -> None:
    conn = connect()
    try:
        conn.execute("PRAGMA journal_mode=WAL")
    finally:
        conn.close()


def _model(entity: str):
    try:
        return MODELS[entity]
    except KeyError as exc:
        raise KeyError(f"unknown entity: {entity}") from exc


def _columns(entity: str) -> Dict[str, str]:
    model = _model(entity)
    out = dict(_META)
    for name in model.FIELDS:
        ftype = model.CONSTRAINTS.get(name, {}).get("type", "str")
        if ftype in ("int", "bool"):
            out[name] = "INTEGER"
        elif ftype in ("float", "money", "quantity"):
            out[name] = "REAL"
        else:
            out[name] = "TEXT"
    return out


COLUMNS = {cap: _columns(cap) for cap in MODELS}


def _table(entity: str) -> Table:
    if entity not in _TABLES:
        columns = [Column("id", Integer, primary_key=True)]
        for name, kind in COLUMNS[entity].items():
            if name == "id":
                continue
            columns.append(Column(name, Integer if kind == "INTEGER" else Float if kind == "REAL" else String))
        _TABLES[entity] = Table(entity, _METADATA, *columns, extend_existing=True)
    return _TABLES[entity]


def _coerce(entity: str, name: str, value: Any):
    if value is None:
        return None
    ftype = _model(entity).CONSTRAINTS.get(name, {}).get("type", "str")
    if ftype == "int":
        return int(value)
    if ftype == "bool":
        return 1 if value else 0
    if ftype in ("float", "money", "quantity"):
        return float(value)
    if ftype in ("date", "datetime", "time"):
        return value.isoformat() if hasattr(value, "isoformat") else str(value)
    return str(value)


def _decode(entity: str, row) -> Optional[Dict[str, Any]]:
    if row is None:
        return None
    data = dict(row._mapping if hasattr(row, "_mapping") else row)
    model = _model(entity)
    for name in model.FIELDS:
        ftype = model.CONSTRAINTS.get(name, {}).get("type", "str")
        value = data.get(name)
        if value is None:
            continue
        if ftype == "bool":
            data[name] = bool(value)
        elif ftype == "int":
            data[name] = int(value)
        elif ftype in ("float", "money", "quantity"):
            data[name] = float(value)
    return data


def save(entity: str, record: Dict[str, Any], tenant_id: str) -> Dict[str, Any]:
    table = _table(entity)
    now = _dt.datetime.now(_dt.timezone.utc).isoformat()
    payload = {"tenant_id": str(tenant_id), "created_at": now, "updated_at": now}
    for name in COLUMNS[entity]:
        if name in payload or name == "id":
            continue
        payload[name] = _coerce(entity, name, (record or {}).get(name))
    with db.engine().begin() as conn:
        result = conn.execute(sa_insert(table).values(**payload))
        new_id = result.inserted_primary_key[0]
        row = conn.execute(sa_select(table).where(table.c.id == new_id)).first()
    return _decode(entity, row)


def get(entity: str, record_id, tenant_id: str) -> Optional[Dict[str, Any]]:
    table = _table(entity)
    with db.engine().connect() as conn:
        row = conn.execute(sa_select(table).where(table.c.id == record_id,
                                                 table.c.tenant_id == str(tenant_id))).first()
    return _decode(entity, row)


def list_all(entity: str, tenant_id: str) -> List[Dict[str, Any]]:
    table = _table(entity)
    with db.engine().connect() as conn:
        rows = conn.execute(sa_select(table).where(table.c.tenant_id == str(tenant_id))
                            .order_by(table.c.id)).fetchall()
    return [_decode(entity, row) for row in rows]


def query(entity: str, tenant_id: str, where: str = "", params=()) -> List[Dict[str, Any]]:
    """Compatibility helper: filter in Python over the tenant's rows."""
    rows = list_all(entity, tenant_id)
    if not where:
        return rows
    return [row for row in rows if all(str(row.get(k)) == str(v) for k, v in (params or []))]


def update(entity: str, record_id, changes: Dict[str, Any], tenant_id: str) -> Optional[Dict[str, Any]]:
    current = get(entity, record_id, tenant_id)
    if current is None:
        return None
    merged = dict(current)
    merged.update(changes or {})
    table = _table(entity)
    values = {name: _coerce(entity, name, merged.get(name)) for name in COLUMNS[entity]
              if name not in ("id", "tenant_id", "created_at", "updated_at")}
    values["updated_at"] = _dt.datetime.now(_dt.timezone.utc).isoformat()
    with db.engine().begin() as conn:
        conn.execute(sa_update(table).where(table.c.id == record_id,
                                         table.c.tenant_id == str(tenant_id)).values(**values))
    return get(entity, record_id, tenant_id)


def delete(entity: str, record_id, tenant_id: str) -> bool:
    table = _table(entity)
    with db.engine().begin() as conn:
        result = conn.execute(sa_delete(table).where(table.c.id == record_id,
                                                   table.c.tenant_id == str(tenant_id)))
    return bool(result.rowcount)
