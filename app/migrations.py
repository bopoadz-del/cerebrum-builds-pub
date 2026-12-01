"""Alembic wrappers used by the boot path, the health check and the suite."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory


def _root() -> Path:
    return Path(__file__).resolve().parents[1]


def alembic_config() -> Config:
    cfg = Config(str(_root() / "alembic.ini"))
    cfg.set_main_option("script_location", str(_root() / "alembic"))
    from app import db as _db

    url = _db.database_url()
    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url[len("postgres://"):]
    elif url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


def _enable_wal() -> None:
    from app import store

    try:
        store.enable_wal()
    except Exception:
        pass


def upgrade_head() -> None:
    command.upgrade(alembic_config(), "head")
    _enable_wal()


def upgrade_to(revision: str) -> str:
    command.upgrade(alembic_config(), revision)
    _enable_wal()
    return revision


def downgrade(revision: str) -> str:
    command.downgrade(alembic_config(), revision)
    return revision


def head_revision() -> str | None:
    script = ScriptDirectory.from_config(alembic_config())
    return script.get_current_head()


def current_revision() -> str | None:
    from app import db as _db

    conn = _db.engine().connect()
    try:
        return MigrationContext.configure(conn).get_current_revision()
    finally:
        conn.close()
