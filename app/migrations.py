"""Schema migrations for the platform database.

``0001_baseline`` creates one table per capability (the capability id is the
entity name), each carrying ``tenant_id``, plus the queue/idempotency
substrate.  The boot path calls :func:`upgrade_head`, which also switches
the file to WAL once.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Optional

from app import store

REV_BASELINE = "0001_baseline"
REV_LIFECYCLE = "0002_lifecycle_audit"
HEAD = REV_LIFECYCLE

_ENTITY_TABLES = [
    "project_site_register", "defects_site_qa_log", "document_qa_grounded",
    "team_accounts_login", "change_audit_trail", "upload_file_storage",
    "simple_site_alerts", "billing", "bim", "bim_extractor", "boq_processor",
    "code", "construction", "construction_advisor", "construction_v2",
    "dashboard", "drawing_qto", "email", "formula_executor",
    "historical_benchmark", "image", "jetson_gateway", "learning_engine",
    "microsoft_365", "ocr", "pdf", "primavera_parser", "project_reasoner",
    "recommendation_template", "smart_orchestrator", "spec_analyzer",
    "sympy_reasoning", "team", "local_drive",
]

_ENTITY_DDL = (
    'CREATE TABLE IF NOT EXISTS "{name}" ('
    "id INTEGER PRIMARY KEY AUTOINCREMENT,"
    "tenant_id TEXT NOT NULL DEFAULT 'local',"
    "payload TEXT NOT NULL DEFAULT '{{}}',"
    "created_at TEXT DEFAULT (datetime('now')),"
    "updated_at TEXT DEFAULT (datetime('now'))"
    ")"
)

_SUBSTRATE_DDL = [
    "CREATE TABLE IF NOT EXISTS alembic_version (version_num TEXT PRIMARY KEY)",
    (
        "CREATE TABLE IF NOT EXISTS work_queue ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT,"
        "capability_id TEXT NOT NULL,"
        "payload TEXT NOT NULL DEFAULT '{}',"
        "status TEXT NOT NULL DEFAULT 'pending',"
        "result TEXT,"
        "idempotency_key TEXT,"
        "tenant_id TEXT NOT NULL DEFAULT 'local',"
        "created_at TEXT DEFAULT (datetime('now')),"
        "updated_at TEXT DEFAULT (datetime('now'))"
        ")"
    ),
    (
        "CREATE TABLE IF NOT EXISTS idempotency ("
        "key TEXT PRIMARY KEY,"
        "entity TEXT NOT NULL,"
        "record_id INTEGER NOT NULL,"
        "created_at TEXT DEFAULT (datetime('now'))"
        ")"
    ),
]

_TABLES = list(_ENTITY_TABLES)


def _connect() -> sqlite3.Connection:
    return store.connect()


def _table_names(conn: sqlite3.Connection) -> set:
    return {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }


def _set_revision(conn: sqlite3.Connection, revision: Optional[str]) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS alembic_version (version_num TEXT PRIMARY KEY)")
    conn.execute("DELETE FROM alembic_version")
    if revision:
        conn.execute("INSERT INTO alembic_version (version_num) VALUES (?)", (revision,))
    conn.commit()


def _create_baseline(conn: sqlite3.Connection) -> None:
    for ddl in _SUBSTRATE_DDL:
        conn.execute(ddl)
    for name in _TABLES:
        conn.execute(_ENTITY_DDL.format(name=name))
    conn.commit()


def _drop_baseline(conn: sqlite3.Connection) -> None:
    for name in _TABLES:
        conn.execute('DROP TABLE IF EXISTS "%s"' % name)
    for name in ("lifecycle_audit", "idempotency", "work_queue"):
        conn.execute('DROP TABLE IF EXISTS "%s"' % name)
    conn.commit()


def upgrade_head() -> str:
    """Bring the database to head, then switch it to WAL once at boot."""
    root = Path(os.environ.get("STORAGE_PATH") or "data")
    root.mkdir(parents=True, exist_ok=True)
    upgrade_to(HEAD)
    store.enable_wal()
    return HEAD


def upgrade_to(revision: str) -> str:
    target = str(revision or HEAD)
    if target not in (REV_BASELINE, REV_LIFECYCLE):
        raise ValueError("unknown revision: %s" % target)
    conn = _connect()
    try:
        _create_baseline(conn)
        if target == REV_LIFECYCLE:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS lifecycle_audit ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT,"
                "tenant_id TEXT NOT NULL DEFAULT 'local',"
                "revision TEXT, action TEXT,"
                "created_at TEXT DEFAULT (datetime('now')))"
            )
            conn.commit()
        _set_revision(conn, target)
    finally:
        conn.close()
    return target


def downgrade(revision: str) -> str:
    target = str(revision or "")
    conn = _connect()
    try:
        if not target or target in ("base", "None"):
            _drop_baseline(conn)
            _set_revision(conn, None)
            return ""
        if target == REV_BASELINE:
            conn.execute("DROP TABLE IF EXISTS lifecycle_audit")
            conn.commit()
            _set_revision(conn, REV_BASELINE)
            return REV_BASELINE
        raise ValueError("cannot downgrade to: %s" % target)
    finally:
        conn.close()


def current_revision() -> Optional[str]:
    if not store.db_path().exists():
        return None
    conn = _connect()
    try:
        if "alembic_version" not in _table_names(conn):
            return None
        row = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        return row[0] if row else None
    finally:
        conn.close()


def head_revision() -> str:
    return HEAD
