"""Database backend selection and connection factory.

SQLite on STORAGE_PATH is the default; a DATABASE_URL selects Postgres.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from app import store


def backend_name() -> str:
    return "postgres" if (os.getenv("DATABASE_URL") or "").strip() else "sqlite"


def sqlite_path() -> Path:
    return store.db_path()


def connect() -> Any:
    if backend_name() == "postgres":
        from sqlalchemy import create_engine

        engine = create_engine(os.environ["DATABASE_URL"], pool_pre_ping=True)
        return engine.connect()
    return store.connect()
