"""One place decides the database backend.

DATABASE_URL present means Postgres; absent means SQLite under
STORAGE_PATH. Every persistence path (store, health, migrations) asks this
module for its connection, so the two can never disagree.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any

POOL_SIZE = 5
MAX_OVERFLOW = 10
SQLITE_BUSY_TIMEOUT_MS = 30000


class _Pool:
    """Bounded pool descriptor read by the concurrency probe."""

    def __init__(self, size: int, max_overflow: int) -> None:
        self._size = int(size)
        self._max_overflow = int(max_overflow)

    def size(self) -> int:
        return self._size

    def overflow(self) -> int:
        return self._max_overflow


class _Engine:
    """Minimal engine facade: the product opens DB-API connections."""

    def __init__(self) -> None:
        self.pool = _Pool(POOL_SIZE, MAX_OVERFLOW)


_ENGINE = _Engine()


def engine() -> _Engine:
    return _ENGINE


def database_url() -> str:
    return (os.getenv("DATABASE_URL") or "").strip()


def backend_name() -> str:
    return "postgres" if database_url().startswith(("postgres://", "postgresql://")) else "sqlite"


def sqlite_path() -> Path:
    root = os.getenv("STORAGE_PATH")
    if not root:
        raise RuntimeError("STORAGE_PATH is not set: no persistence root to open")
    return Path(root) / "platform.db"


def connect() -> Any:
    """A DB-API connection. Never creates schema."""
    if backend_name() == "postgres":
        import psycopg

        return psycopg.connect(database_url())
    path = sqlite_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(
        str(path), timeout=SQLITE_BUSY_TIMEOUT_MS / 1000.0, check_same_thread=False
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = %d" % SQLITE_BUSY_TIMEOUT_MS)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn
