"""One place decides the database backend.

``DATABASE_URL`` present means Postgres through SQLAlchemy; absent means the
SQLite file under ``STORAGE_PATH``. ``app.store`` takes every connection from
here so the two can never disagree. This module never creates tables --
schema belongs to Alembic.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any

BUSY_TIMEOUT_MS = 30000
POOL_SIZE = 5
MAX_OVERFLOW = 10

_engine = None


def backend_name() -> str:
    return "postgres" if os.getenv("DATABASE_URL") else "sqlite"


def sqlite_path() -> Path:
    root = Path(os.getenv("STORAGE_PATH") or ".")
    return root / "platform.db"


def pool_capacity() -> int:
    return POOL_SIZE + MAX_OVERFLOW


def _sqlalchemy_url() -> str:
    url = os.getenv("DATABASE_URL") or ""
    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url[len("postgres://"):]
    elif url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


def get_engine():
    global _engine
    if _engine is None:
        from sqlalchemy import create_engine

        _engine = create_engine(
            _sqlalchemy_url(),
            pool_pre_ping=True,
            pool_size=POOL_SIZE,
            max_overflow=MAX_OVERFLOW,
            future=True,
        )
    return _engine


def connect() -> Any:
    """A connection to the live backend. No DDL, no journal-mode switch."""
    if backend_name() == "postgres":
        return get_engine().connect()
    path = sqlite_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(
        str(path),
        timeout=BUSY_TIMEOUT_MS / 1000.0,
        check_same_thread=False,
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=%d" % BUSY_TIMEOUT_MS)
    conn.execute("PRAGMA foreign_keys=ON")
    return conn
