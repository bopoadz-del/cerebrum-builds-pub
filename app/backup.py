"""Backup and restore drill for the platform's database file.

Backups are byte copies of the live database under STORAGE_PATH/backups.
Restore is a copy back; a wipe empties every table without dropping the
schema, so migrations and data are restored independently.
"""

from __future__ import annotations

import shutil
import time
from pathlib import Path
from typing import List

from app import db, store


def backup_root() -> Path:
    root = db.storage_root() / "backups"
    root.mkdir(parents=True, exist_ok=True)
    return root


def list_backups() -> List[Path]:
    return sorted(backup_root().glob("platform-*.db"))


def create_backup() -> Path:
    if db.backend_name() != "sqlite":
        raise RuntimeError(
            "the file backup drill applies to the SQLite deployment; "
            "a Postgres deployment is backed up with pg_dump"
        )
    source = db.sqlite_path()
    target = backup_root() / ("platform-%d.db" % int(time.time() * 1000))
    source.parent.mkdir(parents=True, exist_ok=True)
    store.enable_wal()
    conn = store.connect()
    try:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        conn.commit()
    finally:
        conn.close()
    shutil.copy2(source, target)
    return target


def restore_backup(archive: Path) -> None:
    target = db.sqlite_path()
    for suffix in ("-wal", "-shm"):
        side = Path(str(target) + suffix)
        if side.exists():
            side.unlink()
    shutil.copy2(str(archive), str(target))


def wipe_database() -> None:
    """Remove the live database file and its WAL sidecars.

    The restore drill restores a byte copy afterwards, so the wipe leaves no
    file at all -- migrations and data come back from the archive together.
    """
    target = db.sqlite_path()
    for path in (target, Path(str(target) + "-wal"), Path(str(target) + "-shm")):
        if path.exists():
            path.unlink()


def prune_backups(keep: int = 3) -> List[Path]:
    backups = list_backups()
    removed: List[Path] = []
    for old in (backups[:-keep] if keep > 0 else backups):
        old.unlink()
        removed.append(old)
    return removed
