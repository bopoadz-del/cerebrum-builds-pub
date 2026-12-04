"""Alembic wrappers used by boot, health and the lifecycle suite.

``upgrade_head`` is the one boot migration: it creates the declared schema,
switches the SQLite file to WAL once, and refuses to pretend it ran when
Alembic fails.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Optional

from app import db

_ROOT = Path(__file__).resolve().parents[1]
_LOCK = threading.Lock()


def _config():
    from alembic.config import Config

    cfg = Config(str(_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db.database_url())
    cfg.attributes["configure_logger"] = False
    return cfg


def _script():
    from alembic.script import ScriptDirectory

    return ScriptDirectory.from_config(_config())


def _prepare() -> None:
    if db.backend_name() == "sqlite":
        db.sqlite_path().parent.mkdir(parents=True, exist_ok=True)


def upgrade_head() -> Optional[str]:
    from alembic import command

    with _LOCK:
        _prepare()
        command.upgrade(_config(), "head")
        if db.backend_name() == "sqlite":
            conn = db.connect()
            try:
                conn.execute("PRAGMA journal_mode=WAL")
                conn.commit()
            finally:
                conn.close()
    return current_revision()


def upgrade_to(revision: str) -> Optional[str]:
    from alembic import command

    with _LOCK:
        _prepare()
        command.upgrade(_config(), revision)
    return current_revision()


def downgrade(revision: str) -> Optional[str]:
    from alembic import command

    with _LOCK:
        command.downgrade(_config(), revision)
    return current_revision()


def current_revision() -> Optional[str]:
    from alembic import command
    from alembic.runtime.migration import MigrationContext

    conn = db.engine().connect()
    try:
        context = MigrationContext.configure(conn)
        return context.get_current_revision()
    finally:
        conn.close()


def head_revision() -> Optional[str]:
    return _script().get_current_head()
