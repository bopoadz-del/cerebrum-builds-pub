"""Alembic wrappers: the one place the schema is applied or rolled back.

``connect()`` never creates a table; boot calls :func:`upgrade_head`, which
also switches the SQLite file to WAL once.
"""

from __future__ import annotations

import threading
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory

from app import db

ROOT = Path(__file__).resolve().parents[1]
SCRIPT_LOCATION = ROOT / "alembic"
_LOCK = threading.Lock()


def _url() -> str:
    if db.backend_name() == "postgres":
        url = db.database_url()
        if url.startswith("postgres://"):
            url = "postgresql://" + url[len("postgres://") :]
        if url.startswith("postgresql://"):
            url = "postgresql+psycopg://" + url[len("postgresql://") :]
        return url
    path = db.sqlite_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    return "sqlite:///" + str(path)


def config() -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(SCRIPT_LOCATION))
    cfg.set_main_option("sqlalchemy.url", _url())
    return cfg


def head_revision() -> str | None:
    script = ScriptDirectory.from_config(config())
    return script.get_current_head()


def current_revision() -> str | None:
    from sqlalchemy import create_engine

    engine = create_engine(_url(), future=True)
    try:
        with engine.connect() as conn:
            context = MigrationContext.configure(conn)
            return context.get_current_revision()
    finally:
        engine.dispose()


def upgrade_head() -> None:
    with _LOCK:
        command.upgrade(config(), "head")
    if db.backend_name() == "sqlite":
        from app import store

        store.enable_wal()


def upgrade_to(revision: str) -> None:
    with _LOCK:
        command.upgrade(config(), revision)


def downgrade(revision: str) -> None:
    with _LOCK:
        command.downgrade(config(), revision)


def stamp(revision: str) -> None:
    with _LOCK:
        command.stamp(config(), revision)
