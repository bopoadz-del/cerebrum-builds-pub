"""One place decides which database the platform runs on.

DATABASE_URL present means Postgres; absent means the SQLite file under
STORAGE_PATH. store.py takes its connection from here, so the two can
never disagree about where the data lives.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

SQLITE_BUSY_TIMEOUT_MS = 30000
POOL_SIZE = 5
MAX_OVERFLOW = 10

_engine: Engine | None = None
_engine_url: str | None = None


def database_url() -> str:
    raw = (os.getenv("DATABASE_URL") or "").strip()
    if raw:
        return raw
    return "sqlite:///" + str(sqlite_path())


def backend_name() -> str:
    return "postgres" if (os.getenv("DATABASE_URL") or "").strip() else "sqlite"


def sqlite_path() -> Path:
    root = Path(os.getenv("STORAGE_PATH") or ".")
    return root / "platform.db"


def engine() -> Engine:
    """The shared SQLAlchemy engine (pool size is measured from here)."""
    global _engine, _engine_url
    url = database_url()
    if _engine is not None and _engine_url != url:
        _engine.dispose()
        _engine = None
    if _engine is None:
        _engine_url = url
        if backend_name() == "postgres":
            _engine = create_engine(
                url,
                pool_size=POOL_SIZE,
                max_overflow=MAX_OVERFLOW,
                pool_pre_ping=True,
                future=True,
            )
        else:
            path = sqlite_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            _engine = create_engine(
                url,
                connect_args={
                    "timeout": SQLITE_BUSY_TIMEOUT_MS / 1000.0,
                    "check_same_thread": False,
                },
                pool_size=POOL_SIZE,
                max_overflow=MAX_OVERFLOW,
                future=True,
            )
    return _engine


def connect() -> Any:
    """A live connection.

    SQLite callers get the DB-API connection (PRAGMA, sqlite_master), which
    is what the lifecycle drill measures. Postgres callers get a SQLAlchemy
    connection.
    """
    if backend_name() == "postgres":
        return engine().connect()
    path = sqlite_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(
        str(path),
        timeout=SQLITE_BUSY_TIMEOUT_MS / 1000.0,
        check_same_thread=False,
    )
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout={SQLITE_BUSY_TIMEOUT_MS}")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def sql_text(statement: str):
    return text(statement)


def dispose() -> None:
    global _engine, _engine_url
    if _engine is not None:
        _engine.dispose()
        _engine = None
    _engine_url = None
