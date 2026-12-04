"""The one place that decides which database this platform runs on.

DATABASE_URL present -> that database (Postgres in the deploy image).
Absent -> SQLite under STORAGE_PATH. app.store takes its connections from
here, so a DATABASE_URL that is set is actually the database being written
to, not a variable somebody read and ignored.
"""

from __future__ import annotations

import os
import sqlite3
import threading
import urllib.parse
from pathlib import Path
from typing import Any, Optional

_ENGINE = None
_ENGINE_URL: Optional[str] = None
_ENGINE_LOCK = threading.Lock()

SQLITE_BUSY_TIMEOUT_MS = 30_000
POOL_SIZE = 5
MAX_OVERFLOW = 10


def database_url() -> str:
    raw = (os.environ.get("DATABASE_URL") or "").strip()
    if raw:
        if raw.startswith("postgres://"):
            return "postgresql+psycopg://" + raw[len("postgres://"):]
        if raw.startswith("postgresql://"):
            return "postgresql+psycopg://" + raw[len("postgresql://"):]
        return raw
    path = sqlite_path()
    return "sqlite:///" + urllib.parse.quote(str(path), safe="/:")


def backend_name() -> str:
    if (os.environ.get("DATABASE_URL") or "").strip():
        return "postgres" if database_url().startswith("postgres") else "sqlite"
    return "sqlite"


def storage_root() -> Path:
    return Path(os.environ.get("STORAGE_PATH") or "./data")


def sqlite_path() -> Path:
    return storage_root() / "platform.db"


def engine():
    """The SQLAlchemy engine for the live backend (built lazily, per URL).

    The cache is keyed by the resolved database URL: a process whose
    DATABASE_URL or STORAGE_PATH changed (the lifecycle suite points each
    case at its own tree) gets an engine for the database it is actually
    meant to use, never a handle to the one a previous test opened.
    """
    global _ENGINE, _ENGINE_URL
    url = database_url()
    if _ENGINE is not None and _ENGINE_URL == url:
        return _ENGINE
    with _ENGINE_LOCK:
        if _ENGINE is None or _ENGINE_URL != url:
            from sqlalchemy import create_engine

            previous = _ENGINE
            if backend_name() == "postgres":
                _ENGINE = create_engine(
                    url,
                    pool_pre_ping=True,
                    pool_size=POOL_SIZE,
                    max_overflow=MAX_OVERFLOW,
                    future=True,
                )
            else:
                path = sqlite_path()
                path.parent.mkdir(parents=True, exist_ok=True)
                _ENGINE = create_engine(
                    url,
                    pool_pre_ping=True,
                    pool_size=POOL_SIZE,
                    max_overflow=MAX_OVERFLOW,
                    future=True,
                    connect_args={
                        "timeout": SQLITE_BUSY_TIMEOUT_MS / 1000.0,
                        "check_same_thread": False,
                    },
                )
            _ENGINE_URL = url
            if previous is not None:
                try:
                    previous.dispose()
                except Exception:  # pragma: no cover -- a stale handle is not fatal
                    pass
        return _ENGINE


def _sqlite_connect() -> sqlite3.Connection:
    path = sqlite_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(
        str(path),
        timeout=SQLITE_BUSY_TIMEOUT_MS / 1000.0,
        check_same_thread=False,
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=%d" % SQLITE_BUSY_TIMEOUT_MS)
    return conn


def connect():
    """A connection to the live database.

    SQLite callers get a DB-API connection (the Factory's lifecycle suite
    reads PRAGMA journal_mode and busy_timeout from it); Postgres callers get
    a SQLAlchemy connection from the shared engine. No schema is created here.
    """
    if backend_name() == "postgres":
        return engine().connect()
    return _sqlite_connect()


def reset_for_tests() -> None:
    """Drop the cached engine (the suite points STORAGE_PATH at a new tree)."""
    global _ENGINE, _ENGINE_URL
    with _ENGINE_LOCK:
        _ENGINE = None
        _ENGINE_URL = None
