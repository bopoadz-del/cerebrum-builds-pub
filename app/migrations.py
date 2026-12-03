"""Alembic wrappers used by the boot path, tests and the data lifecycle.

The schema itself lives in ``alembic/versions``; this module only drives it.
WAL and a busy timeout are set once here on the SQLite file, so ``connect()``
does not race a journal-mode switch per connection.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from app import db as _db

ROOT = Path(__file__).resolve().parents[1]
SCRIPT_LOCATION = ROOT / "alembic"


def _config():
    from alembic.config import Config

    cfg = Config()
    cfg.set_main_option("script_location", str(SCRIPT_LOCATION))
    cfg.set_main_option("sqlalchemy.url", _db.db_url())
    return cfg


def _boot_journal() -> None:
    if _db.backend_name() != "sqlite":
        return
    path = _db.sqlite_path()
    if not path.parent.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = _db.connect()
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        conn.execute("PRAGMA busy_timeout = %d" % _db.SQLITE_BUSY_TIMEOUT_MS)
        conn.commit()
    finally:
        conn.close()


def upgrade_head() -> Optional[str]:
    from alembic import command

    _boot_journal()
    command.upgrade(_config(), "head")
    from app import store as _store

    _store.clear_column_cache()
    return current_revision()


def upgrade_to(revision: str) -> str:
    from alembic import command

    _boot_journal()
    command.upgrade(_config(), revision)
    return revision


def downgrade(revision: str) -> str:
    from alembic import command

    command.downgrade(_config(), revision)
    return revision


def current_revision() -> Optional[str]:
    if _db.backend_name() == "postgres":
        sql = "SELECT version_num FROM alembic_version"
    else:
        sql = "SELECT version_num FROM alembic_version"
    conn = _db.connect()
    try:
        rows = conn.execute(sql).fetchall()
        if not rows:
            return None
        return str(rows[0][0])
    except Exception:
        return None
    finally:
        conn.close()


def head_revision() -> Optional[str]:
    try:
        from alembic.script import ScriptDirectory

        return ScriptDirectory.from_config(_config()).get_current_head()
    except Exception:
        return None
