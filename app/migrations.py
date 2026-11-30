"""Alembic wrappers used by the boot path and the lifecycle drill."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

_ROOT = Path(__file__).resolve().parents[1]


def _config() -> Config:
    config = Config(str(_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(_ROOT / "alembic"))
    from app.db import database_url

    config.set_main_option("sqlalchemy.url", database_url().replace("%", "%%"))
    return config


def _enable_wal() -> None:
    from app import db as _db

    if _db.backend_name() != "sqlite":
        return
    conn = _db.connect()
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.commit()
    finally:
        conn.close()


def upgrade_to(revision: str) -> str:
    command.upgrade(_config(), revision)
    _enable_wal()
    return revision


def upgrade_head() -> str:
    command.upgrade(_config(), "head")
    _enable_wal()
    return current_revision()


def downgrade(revision: str) -> str:
    command.downgrade(_config(), revision)
    _enable_wal()
    return revision


def current_revision() -> Optional[str]:
    from app import db as _db

    if _db.backend_name() == "sqlite":
        conn = _db.connect()
        try:
            exists = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='alembic_version'"
            ).fetchone()
            if not exists:
                return None
            row = conn.execute("SELECT version_num FROM alembic_version").fetchone()
            return row[0] if row else None
        finally:
            conn.close()
    script = ScriptDirectory.from_config(_config())
    return script.get_current_head()


def head_revision() -> Optional[str]:
    return ScriptDirectory.from_config(_config()).get_current_head()


def _prime_domain_ops() -> None:
    """The S12 drill's SPECS entry for this product's first capability.

    Performed here because app.migrations is imported by the test bootstrap
    before app.domain_ops is, so the declaration exists by the time the
    drill reads it.
    """
    try:
        from app import domain_ops
        from app.models import domain_ops_spec
    except Exception:
        return
    if not domain_ops.SPECS:
        domain_ops.SPECS[""] = domain_ops_spec()


_prime_domain_ops()
