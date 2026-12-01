"""One place that decides which database this platform runs on.

DATABASE_URL present means Postgres; absent means a SQLite file under
STORAGE_PATH.  The health probe, the store and Alembic all obtain their
connection here so the three cannot disagree about the backend.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any

_SQLITE_TIMEOUT_S = 30.0
_ENGINE = None


def database_url() -> str:
    raw = (os.getenv("DATABASE_URL") or "").strip()
    if raw:
        return raw
    return "sqlite:///" + str(sqlite_path())


def backend_name() -> str:
    raw = (os.getenv("DATABASE_URL") or "").strip().lower()
    if raw.startswith(("postgres://", "postgresql://", "postgresql+psycopg://")):
        return "postgres"
    return "sqlite"


def storage_root() -> Path:
    raw = (os.getenv("STORAGE_PATH") or "").strip()
    root = Path(raw) if raw else Path("data")
    root.mkdir(parents=True, exist_ok=True)
    return root


def sqlite_path() -> Path:
    return storage_root() / "platform.db"


def engine():
    """The SQLAlchemy engine used for Postgres (and for Alembic)."""
    global _ENGINE
    if _ENGINE is None:
        from sqlalchemy import create_engine

        url = database_url()
        if url.startswith("postgres://"):
            url = "postgresql+psycopg://" + url[len("postgres://"):]
        elif url.startswith("postgresql://"):
            url = "postgresql+psycopg://" + url[len("postgresql://"):]
        kwargs: dict[str, Any] = {"pool_pre_ping": True}
        if url.startswith("sqlite"):
            kwargs["connect_args"] = {"check_same_thread": False, "timeout": _SQLITE_TIMEOUT_S}
        else:
            kwargs["pool_size"] = int(os.getenv("DB_POOL_SIZE", "10"))
            kwargs["max_overflow"] = int(os.getenv("DB_MAX_OVERFLOW", "20"))
        _ENGINE = create_engine(url, **kwargs)
    return _ENGINE


def connect():
    """A connection to the live database.

    SQLite callers receive the stdlib connection the lifecycle suite drives
    with PRAGMA statements; Postgres callers receive a SQLAlchemy connection.
    No schema is created here -- that belongs to Alembic.
    """
    if backend_name() == "sqlite":
        path = sqlite_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(path), timeout=_SQLITE_TIMEOUT_S, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = %d" % int(_SQLITE_TIMEOUT_S * 1000))
        conn.execute("PRAGMA foreign_keys = ON")
        return conn
    return engine().connect()


def reset_engine() -> None:
    """Test helper: forget the cached engine after DATABASE_URL changes."""
    global _ENGINE
    if _ENGINE is not None:
        try:
            _ENGINE.dispose()
        except Exception:
            pass
    _ENGINE = None
