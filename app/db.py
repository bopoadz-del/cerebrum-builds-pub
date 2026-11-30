"""One decision about which database this platform runs on.

DATABASE_URL present means Postgres; absent means the SQLite file under
STORAGE_PATH. Nothing else in the product opens a database of its own.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

BUSY_TIMEOUT_MS = 15000


def storage_root() -> Path:
    raw = os.environ.get("STORAGE_PATH")
    if not raw:
        raise RuntimeError("STORAGE_PATH is not set")
    root = Path(raw)
    root.mkdir(parents=True, exist_ok=True)
    return root


def sqlite_path() -> Path:
    return storage_root() / "platform.db"


def backend_name() -> str:
    return "postgres" if (os.environ.get("DATABASE_URL") or "").strip() else "sqlite"


def url() -> str:
    configured = (os.environ.get("DATABASE_URL") or "").strip()
    if configured:
        return configured
    return "sqlite:///" + str(sqlite_path())


def _build_engine() -> Engine:
    target = url()
    kwargs = {"future": True, "pool_pre_ping": True}
    if target.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": BUSY_TIMEOUT_MS / 1000.0}
        kwargs["pool_size"] = 5
        kwargs["max_overflow"] = 10
    return create_engine(target, **kwargs)


_engine: Engine | None = None
_engine_url: str | None = None


def engine() -> Engine:
    global _engine, _engine_url
    target = url()
    if _engine is None or _engine_url != target:
        _engine = _build_engine()
        _engine_url = target
    return _engine


def connect():
    """A connection to the live database (sqlite3 for SQLite)."""
    if backend_name() == "sqlite":
        conn = sqlite3.connect(str(sqlite_path()), timeout=BUSY_TIMEOUT_MS / 1000.0,
                               check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=15000")
        conn.execute("PRAGMA journal_mode=WAL")
        return conn
    return engine().raw_connection()
