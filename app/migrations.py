"""Alembic wrappers: the schema is a revision, never create_all()."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from app import db, store

ROOT = Path(__file__).resolve().parents[1]


def _config() -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db.url())
    return cfg


def upgrade_head() -> str:
    command.upgrade(_config(), "head")
    if db.backend_name() == "sqlite":
        store.enable_wal()
    return current_revision()


def upgrade_to(revision: str) -> str:
    command.upgrade(_config(), revision)
    if db.backend_name() == "sqlite":
        store.enable_wal()
    return current_revision()


def downgrade(revision: str) -> str:
    command.downgrade(_config(), revision)
    return current_revision()


def current_revision():
    if db.backend_name() != "sqlite":
        return None
    conn = store.connect()
    try:
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='alembic_version'"
        ).fetchone()
        if row is None:
            return None
        value = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        return value[0] if value else None
    finally:
        conn.close()


def head_revision():
    return ScriptDirectory.from_config(_config()).get_current_head()
