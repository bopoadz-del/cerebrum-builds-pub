"""Schema migrations for the platform's persisted records.

Two revisions ship here: ``0001_baseline`` creates one table per declared
capability entity, and ``0002_lifecycle_audit`` adds the lifecycle audit
table. ``upgrade_head`` is the boot path: it applies every revision and puts
SQLite into WAL mode. ``connect`` never migrates.
"""

from __future__ import annotations

import os
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List

from app import db as _db
from app.models import ENTITIES

REV_BASELINE = "0001_baseline"
REV_LIFECYCLE = "0002_lifecycle_audit"
REVISIONS: List[str] = [REV_BASELINE, REV_LIFECYCLE]

AUDIT_TABLE = "lifecycle_audit"

_ENSURED: Dict[str, str] = {}
_SCHEMA_LOCK = threading.RLock()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _q(sql: str) -> str:
    if _db.backend_name() == "postgres":
        return sql.replace("?", "%s")
    return sql


def _exec(conn: Any, sql: str, params: tuple = ()) -> Any:
    cursor = conn.cursor()
    cursor.execute(_q(sql), params)
    return cursor


def _table_sql(name: str) -> str:
    if _db.backend_name() == "postgres":
        return (
            f'CREATE TABLE IF NOT EXISTS "{name}" ('
            'id SERIAL PRIMARY KEY, '
            "tenant_id TEXT NOT NULL, "
            "created_at TEXT NOT NULL, "
            "updated_at TEXT NOT NULL, "
            "data TEXT NOT NULL)"
        )
    return (
        f'CREATE TABLE IF NOT EXISTS "{name}" ('
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "tenant_id TEXT NOT NULL, "
        "created_at TEXT NOT NULL, "
        "updated_at TEXT NOT NULL, "
        "data TEXT NOT NULL)"
    )


def _ensure_version_table(conn: Any) -> None:
    _exec(
        conn,
        "CREATE TABLE IF NOT EXISTS _migrations ("
        "revision TEXT PRIMARY KEY, applied_at TEXT NOT NULL)",
    )


def _apply_up(revision: str, conn: Any) -> None:
    if revision == REV_BASELINE:
        for entity in ENTITIES:
            _exec(conn, _table_sql(entity))
    elif revision == REV_LIFECYCLE:
        _exec(conn, _table_sql(AUDIT_TABLE))
    else:
        raise ValueError(f"unknown revision: {revision}")
    _exec(
        conn,
        "INSERT INTO _migrations (revision, applied_at) VALUES (?, ?)",
        (revision, _now()),
    )


def _apply_down(revision: str, conn: Any) -> None:
    if revision == REV_LIFECYCLE:
        _exec(conn, f'DROP TABLE IF EXISTS "{AUDIT_TABLE}"')
    elif revision == REV_BASELINE:
        for entity in ENTITIES:
            _exec(conn, f'DROP TABLE IF EXISTS "{entity}"')
    else:
        raise ValueError(f"unknown revision: {revision}")
    _exec(conn, "DELETE FROM _migrations WHERE revision = ?", (revision,))


def _applied(conn: Any) -> List[str]:
    cursor = _exec(conn, "SELECT revision FROM _migrations ORDER BY revision")
    rows = cursor.fetchall()
    return [row[0] for row in rows]


def _open() -> Any:
    conn = _db.connect()
    _ensure_version_table(conn)
    return conn


def current_revision() -> str | None:
    conn = _open()
    try:
        applied = _applied(conn)
        conn.commit()
        return applied[-1] if applied else None
    finally:
        conn.close()


def head_revision() -> str:
    return REVISIONS[-1]


def upgrade_to(revision: str) -> str:
    if revision not in REVISIONS:
        raise ValueError(f"unknown revision: {revision}")
    with _SCHEMA_LOCK:
        return _upgrade_to_locked(revision)


def _upgrade_to_locked(revision: str) -> str:
    conn = _open()
    try:
        applied = set(_applied(conn))
        for candidate in REVISIONS:
            if candidate not in applied:
                _apply_up(candidate, conn)
            if candidate == revision:
                break
        conn.commit()
        if _db.backend_name() == "sqlite":
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute(f"PRAGMA busy_timeout = {_db.SQLITE_BUSY_TIMEOUT_MS}")
        conn.commit()
        return revision
    finally:
        conn.close()


def upgrade_head() -> str:
    return upgrade_to(head_revision())


def downgrade(revision: str) -> str:
    if revision not in REVISIONS:
        raise ValueError(f"unknown revision: {revision}")
    conn = _open()
    try:
        applied = _applied(conn)
        keep = REVISIONS[: REVISIONS.index(revision) + 1]
        for candidate in reversed(applied):
            if candidate not in keep:
                _apply_down(candidate, conn)
        conn.commit()
        return revision
    finally:
        conn.close()


def ensure_schema() -> str:
    """Idempotent boot path used by routes that may serve before startup.

    It bootstraps an empty database to head but never advances a database
    that already has a revision: an operator (or a lifecycle drill) that
    migrated to ``0001_baseline`` on purpose must stay there until they run
    the next upgrade themselves.
    """
    key = str(_db.backend_name()) + ":" + (
        _db.database_url() if _db.backend_name() == "postgres" else str(_db.sqlite_path())
    )
    if _ENSURED.get(key):
        return _ENSURED[key]
    with _SCHEMA_LOCK:
        if _ENSURED.get(key):
            return _ENSURED[key]
        applied = _applied_from_disk()
        revision = upgrade_head() if not applied else applied[-1]
        _ENSURED[key] = revision
        return revision


def _applied_from_disk() -> List[str]:
    conn = _open()
    try:
        applied = _applied(conn)
        conn.commit()
        return applied
    finally:
        conn.close()


def reset_cache() -> None:
    _ENSURED.clear()
