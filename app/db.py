"""One place decides which database the platform runs on.

``DATABASE_URL`` present means Postgres; absent means the SQLite file under
``STORAGE_PATH``. ``app.store`` obtains every connection from here so the two
can never disagree about where the data lives.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any, Iterable

DB_FILE_NAME = "platform.db"
DEFAULT_SQLITE_DIR = "./data"
#: How long a SQLite writer waits for the single write lock. WAL allows one
#: writer at a time, and on a slow filesystem a burst of concurrent creates
#: can serialise behind fsync for several seconds; a five-second wait turns
#: that queue into SQLITE_BUSY ("database is locked") instead of patience.
DEFAULT_SQLITE_BUSY_TIMEOUT_MS = 30000


def sqlite_busy_timeout_ms() -> int:
    try:
        return max(1000, int(os.environ["SQLITE_BUSY_TIMEOUT_MS"]))
    except (KeyError, ValueError):
        return DEFAULT_SQLITE_BUSY_TIMEOUT_MS


class DatabaseConfigError(RuntimeError):
    """The configured database cannot be used as asked."""


def database_url() -> str:
    return (os.getenv("DATABASE_URL") or "").strip()


def backend_name() -> str:
    url = database_url()
    if not url:
        return "sqlite"
    if url.startswith("postgres://") or url.startswith("postgresql://"):
        return "postgres"
    raise DatabaseConfigError(
        "DATABASE_URL must be a postgres:// or postgresql:// URL, got "
        f"{url.split(':', 1)[0]!r}"
    )


def storage_root() -> Path:
    raw = (os.getenv("STORAGE_PATH") or DEFAULT_SQLITE_DIR).strip()
    return Path(raw)


def sqlite_path() -> Path:
    root = storage_root()
    if root.suffix == ".db":
        return root
    return root / DB_FILE_NAME


def connect() -> Any:
    """A connection to the configured database.

    SQLite: a standard ``sqlite3`` connection with a busy timeout, WAL
    handled once at boot by ``app.migrations.upgrade_head``. Never creates a
    table -- schema belongs to alembic.
    """
    backend = backend_name()
    if backend == "sqlite":
        path = sqlite_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        busy_ms = sqlite_busy_timeout_ms()
        conn = sqlite3.connect(
            str(path),
            timeout=busy_ms / 1000.0,
            check_same_thread=False,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = %d" % busy_ms)
        return conn
    if backend == "postgres":
        try:
            from sqlalchemy import create_engine
        except ImportError as exc:  # pragma: no cover - deployment guard
            raise DatabaseConfigError("Postgres requires sqlalchemy") from exc
        engine = _postgres_engine(create_engine)
        return engine.connect()
    raise DatabaseConfigError(f"unsupported database backend: {backend}")


_ENGINES: dict[str, Any] = {}


def _postgres_engine(create_engine):
    url = database_url()
    engine = _ENGINES.get(url)
    if engine is None:
        engine = create_engine(url, pool_pre_ping=True, future=True)
        _ENGINES[url] = engine
    return engine


def execute(conn: Any, sql: str, params: Iterable[Any] = ()) -> Any:
    """Run one statement on either backend with bound parameters."""
    return conn.execute(sql, tuple(params))


def is_sqlite(conn: Any) -> bool:
    return isinstance(conn, sqlite3.Connection)


def rows(conn: Any, sql: str, params: Iterable[Any] = ()) -> list[dict]:
    result = execute(conn, sql, params)
    fetched = result.fetchall()
    out: list[dict] = []
    for row in fetched:
        if isinstance(row, sqlite3.Row):
            out.append({k: row[k] for k in row.keys()})
        elif hasattr(row, "_mapping"):
            out.append(dict(row._mapping))
        else:
            out.append(dict(row))
    return out
