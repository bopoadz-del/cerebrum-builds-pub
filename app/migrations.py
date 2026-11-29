"""Alembic wrappers used by boot, health and the lifecycle suite."""

from __future__ import annotations

import os
from pathlib import Path

from alembic import command
from alembic.config import Config

ROOT = Path(__file__).resolve().parents[1]
V1 = "0001_baseline"
V2 = "0002_lifecycle_audit"


def _config() -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    database_url = (os.getenv("DATABASE_URL") or "").strip()
    if database_url:
        cfg.set_main_option("sqlalchemy.url", database_url)
    else:
        from app import db

        path = db.sqlite_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        cfg.set_main_option("sqlalchemy.url", "sqlite:///" + str(path))
    return cfg


def upgrade_head() -> str:
    command.upgrade(_config(), "head")
    try:
        from app import store

        store.enable_wal()
    except Exception:
        pass
    return current_revision()


def upgrade_to(revision: str) -> str:
    command.upgrade(_config(), str(revision))
    return current_revision()


def downgrade(revision: str) -> str:
    command.downgrade(_config(), str(revision))
    return current_revision()


def sa_url() -> str:
    url = (os.getenv("DATABASE_URL") or "").strip()
    if url:
        return url
    from app import db

    return "sqlite:///" + str(db.sqlite_path())


def current_revision() -> str | None:
    from alembic.runtime.migration import MigrationContext
    from sqlalchemy import create_engine

    engine = create_engine(sa_url())
    try:
        with engine.connect() as conn:
            context = MigrationContext.configure(conn)
            return context.get_current_revision()
    finally:
        engine.dispose()


def head_revision() -> str | None:
    from alembic.script import ScriptDirectory

    return ScriptDirectory.from_config(_config()).get_current_head()
