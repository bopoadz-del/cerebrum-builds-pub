"""One place that decides which database the platform runs on.

``DATABASE_URL`` present means Postgres; absent means SQLite under
``STORAGE_PATH``. Every connection in the product goes through this module,
so a deployment cannot believe it is on one backend while writing to another.

Connections expose a DB-API style ``execute``/``fetchall`` surface and a
``close``; SQL is written with ``?`` placeholders and translated for the
Postgres driver here, once.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any, Optional

SQLITE_BUSY_TIMEOUT_MS = 15000
DEFAULT_STORAGE_DIR = "./data"
DATABASE_FILE = "platform.db"


def database_url() -> Optional[str]:
    return (os.getenv("DATABASE_URL") or "").strip() or None


def backend_name() -> str:
    return "postgres" if database_url() else "sqlite"


def sqlite_path() -> Path:
    root = Path(os.getenv("STORAGE_PATH") or DEFAULT_STORAGE_DIR)
    return root / DATABASE_FILE


def db_url() -> str:
    url = database_url()
    if url:
        return url
    return "sqlite:///" + str(sqlite_path())


def _translate(sql: str) -> str:
    return sql.replace("?", "%s")


class _SqliteConnection:
    """A sqlite3 connection with the shared execute surface."""

    def __init__(self, raw: sqlite3.Connection) -> None:
        self.raw = raw

    def execute(self, sql: str, params: Any = ()) -> sqlite3.Cursor:
        return self.raw.execute(sql, params)

    def executemany(self, sql: str, seq: Any) -> sqlite3.Cursor:
        return self.raw.executemany(sql, seq)

    def executescript(self, script: str) -> sqlite3.Cursor:
        return self.raw.executescript(script)

    def commit(self) -> None:
        self.raw.commit()

    def rollback(self) -> None:
        self.raw.rollback()

    def close(self) -> None:
        self.raw.close()

    @property
    def connection(self) -> sqlite3.Connection:
        return self.raw


class _PostgresConnection:
    """A psycopg connection with ``?`` placeholders and cursor helpers."""

    def __init__(self, raw: Any) -> None:
        self.raw = raw

    def execute(self, sql: str, params: Any = ()):
        return self.raw.execute(_translate(sql), params)

    def executemany(self, sql: str, seq: Any):
        cursor = self.raw.cursor()
        cursor.executemany(_translate(sql), seq)
        return cursor

    def commit(self) -> None:
        self.raw.commit()

    def rollback(self) -> None:
        self.raw.rollback()

    def close(self) -> None:
        self.raw.close()

    @property
    def connection(self) -> Any:
        return self.raw


def connect() -> Any:
    """Open a connection to the live database. Never creates schema."""
    url = database_url()
    if url:
        import psycopg

        return _PostgresConnection(psycopg.connect(url, autocommit=False))
    path = sqlite_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = sqlite3.connect(str(path), timeout=SQLITE_BUSY_TIMEOUT_MS / 1000.0)
    raw.row_factory = sqlite3.Row
    raw.execute("PRAGMA busy_timeout = %d" % SQLITE_BUSY_TIMEOUT_MS)
    return _SqliteConnection(raw)
