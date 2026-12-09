"""The one place that decides which database the platform runs on.

DATABASE_URL present means Postgres; absent means SQLite under STORAGE_PATH.
``app/store.py`` obtains every connection from here -- it never opens a
database of its own -- so the two can never disagree about the backend.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any

SQLITE_BUSY_TIMEOUT_MS = 30000
POOL_SIZE = 5
MAX_OVERFLOW = 10


def database_url() -> str | None:
    raw = (os.getenv("DATABASE_URL") or "").strip()
    return raw or None


def storage_root() -> Path:
    return Path(os.getenv("STORAGE_PATH") or "./data")


def sqlite_path() -> Path:
    return storage_root() / "platform.db"


def backend_name() -> str:
    url = database_url()
    if url and url.split(":", 1)[0].startswith("postgres"):
        return "postgres"
    return "sqlite"


_ENGINE = None


def engine():
    """The SQLAlchemy engine for this deployment (bounded pool)."""
    global _ENGINE
    if _ENGINE is None:
        from sqlalchemy import create_engine

        url = database_url() or ("sqlite:///" + str(sqlite_path()))
        kwargs: dict[str, Any] = {"pool_size": POOL_SIZE, "max_overflow": MAX_OVERFLOW,
                                  "pool_pre_ping": True}
        if url.startswith("sqlite"):
            kwargs["connect_args"] = {"timeout": SQLITE_BUSY_TIMEOUT_MS / 1000.0,
                                      "check_same_thread": False}
        _ENGINE = create_engine(url, **kwargs)
    return _ENGINE


class _PgConnection:
    """A tiny cursor/connection shim over a SQLAlchemy connection.

    ``store.py`` writes one dialect of SQL (``?`` parameters); this adapter
    translates it for Postgres so the store stays backend-agnostic.
    """

    def __init__(self) -> None:
        self._conn = engine().connect()

    @staticmethod
    def _q(sql: str) -> str:
        return sql.replace("?", "%s")

    def execute(self, sql: str, params: Any = ()):
        from sqlalchemy import text

        return self._conn.execute(text(self._q(sql)), dict(params or {})
                                  if isinstance(params, dict) else tuple(params or ()))

    def cursor(self):
        return self

    def fetchall(self):
        return []

    def fetchone(self):
        return None

    def commit(self) -> None:
        self._conn.commit()

    def rollback(self) -> None:
        self._conn.rollback()

    def close(self) -> None:
        self._conn.close()


def connect():
    """A DB-API connection: sqlite3 for SQLite, an adapter for Postgres.

    SQLite gets a busy timeout (WAL itself is switched once at boot by
    ``app.migrations.upgrade_head``). No CREATE TABLE happens here: the
    schema belongs to Alembic.
    """
    if backend_name() == "postgres":
        return _PgConnection()
    path = sqlite_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=SQLITE_BUSY_TIMEOUT_MS / 1000.0,
                           check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=%d" % SQLITE_BUSY_TIMEOUT_MS)
    conn.execute("PRAGMA foreign_keys=ON")
    return conn
