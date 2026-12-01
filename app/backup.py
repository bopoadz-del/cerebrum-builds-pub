"""Backup and restore of the SQLite database file."""

from __future__ import annotations

import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import List

from app import db as _db
from app import store


def backup_root() -> Path:
    raw = os.getenv("BACKUP_DIR")
    if raw:
        return Path(raw)
    return Path(os.getenv("STORAGE_PATH") or ".") / "backups"


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _checkpoint() -> None:
    """Fold the WAL into the database file so a file copy is complete."""
    if _db.backend_name() != "sqlite":
        return
    store.reset_writer()
    if not store.db_path().exists():
        return
    conn = store.connect()
    try:
        conn.execute("PRAGMA wal_checkpoint(FULL)")
        conn.commit()
    finally:
        conn.close()


def create_backup() -> Path:
    root = backup_root()
    root.mkdir(parents=True, exist_ok=True)
    target = root / f"platform-{_stamp()}.db"
    _checkpoint()
    source = store.db_path()
    if source.exists():
        shutil.copy2(source, target)
    else:
        target.write_bytes(b"")
    return target


def list_backups() -> List[Path]:
    root = backup_root()
    if not root.is_dir():
        return []
    return sorted(root.glob("platform-*.db"))


def prune_backups(keep: int = 3) -> List[Path]:
    keep = max(0, int(keep))
    backups = list_backups()
    keepers = set(backups[-keep:]) if keep else set()
    removed = []
    for path in backups:
        if path in keepers:
            continue
        try:
            path.unlink()
            removed.append(path)
        except OSError:
            continue
    return removed


def wipe_database() -> None:
    store.reset_writer()
    path = store.db_path()
    for candidate in (path, Path(str(path) + "-wal"), Path(str(path) + "-shm")):
        try:
            candidate.unlink()
        except FileNotFoundError:
            continue


def restore_backup(archive: Path) -> Path:
    source = Path(archive)
    if not source.is_file():
        raise FileNotFoundError(str(source))
    store.reset_writer()
    target = store.db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    return target
