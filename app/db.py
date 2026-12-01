"""The one place that decides which database the platform runs on.

A SQLite file under ``STORAGE_PATH`` is the default. When ``DATABASE_URL``
names Postgres the same store speaks to it through psycopg. Nothing here
creates a schema: migrations own the DDL, and ``connect()`` only opens a
connection so ``/health`` can tell an empty disk from a live database.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any

SQLITE_BUSY_TIMEOUT_MS = 5000


def backend_name() -> str:
    url = (os.getenv("DATABASE_URL") or "").strip()
    if url.startswith(("postgres://", "postgresql://", "postgresql+")):
        return "postgres"
    return "sqlite"


def storage_root() -> Path:
    raw = os.getenv("STORAGE_PATH")
    if not raw:
        raise RuntimeError("STORAGE_PATH is unset: the platform has no persistent disk")
    return Path(raw)


def sqlite_path() -> Path:
    return storage_root() / "platform.db"


def database_url() -> str:
    url = (os.getenv("DATABASE_URL") or "").strip()
    if not url:
        raise RuntimeError("DATABASE_URL is unset")
    return url


def connect() -> Any:
    """Open a connection to the configured database.

    SQLite gets a busy timeout and a row factory; no table is created here.
    """
    if backend_name() == "postgres":
        import psycopg

        conn = psycopg.connect(database_url(), connect_timeout=10)
        return conn
    path = sqlite_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=SQLITE_BUSY_TIMEOUT_MS / 1000.0)
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout = {SQLITE_BUSY_TIMEOUT_MS}")
    # WAL with synchronous=NORMAL is durable across an application crash and
    # avoids one fsync per insert on a network/container filesystem, where a
    # FULL commit was measured at ~300 ms and made concurrent creates time out.
    conn.execute("PRAGMA synchronous = NORMAL")
    return conn


def writer_connection() -> Any:
    """A persistent SQLite connection for the store's serialized writes.

    The store must not open a database of its own: this factory lives here,
    beside ``connect``, so one module decides the backend. Postgres callers
    keep using ``connect``.
    """
    if backend_name() != "sqlite":
        return connect()
    path = sqlite_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=SQLITE_BUSY_TIMEOUT_MS / 1000.0,
                           check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout = {SQLITE_BUSY_TIMEOUT_MS}")
    conn.execute("PRAGMA synchronous = NORMAL")
    return conn


def rows_as_dicts(conn: Any, cursor: Any) -> list[dict[str, Any]]:
    names = [d[0] for d in (cursor.description or [])]
    out = []
    for row in cursor.fetchall():
        if isinstance(row, sqlite3.Row):
            out.append({name: row[name] for name in names})
        else:
            out.append(dict(zip(names, row)))
    return out


def placeholder(count: int = 1) -> str:
    """Parameter markers for the active backend (``?`` or ``%s``)."""
    marker = "%s" if backend_name() == "postgres" else "?"
    return ", ".join([marker] * count)


def resolved_url() -> str:
    """The SQLAlchemy URL for the engine this platform actually runs on.

    Alembic's ``env.py`` imports this instead of keeping its own copy, so a
    migration and the serving process can never disagree about the database.
    """
    if backend_name() == "postgres":
        return database_url()
    path = sqlite_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    return "sqlite:///" + str(path)
