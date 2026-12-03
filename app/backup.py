"""Backup and restore drill for the SQLite database.

A backup is a consistent copy produced by SQLite's own backup API, named
``platform-<utc timestamp>Z.db`` under ``BACKUP_DIR`` (default
``<STORAGE_PATH>/backups``). Restore replaces the live file, so a drill is a
real wipe-and-restore, not a configuration flag.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import List

from app import db as _db
from app import store


def backup_root() -> Path:
    raw = os.getenv("BACKUP_DIR")
    if raw:
        return Path(raw)
    return store.db_path().parent / "backups"


def list_backups() -> List[Path]:
    root = backup_root()
    if not root.is_dir():
        return []
    return sorted(path for path in root.glob("platform-*.db") if path.is_file())


def create_backup() -> Path:
    if _db.backend_name() != "sqlite":
        raise RuntimeError("logical backup is implemented for the SQLite store")
    root = backup_root()
    root.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    target = root / ("platform-%s.db" % stamp)
    source = store.db_path()
    live = sqlite3.connect(str(source))
    try:
        copy = sqlite3.connect(str(target))
        try:
            live.backup(copy)
        finally:
            copy.close()
    finally:
        live.close()
    return target


def wipe_database() -> None:
    path = store.db_path()
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(str(path) + suffix)
        if candidate.exists():
            candidate.unlink()


def restore_backup(archive: Path) -> None:
    archive = Path(archive)
    if not archive.is_file():
        raise FileNotFoundError(str(archive))
    path = store.db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    for suffix in ("-wal", "-shm"):
        side = Path(str(path) + suffix)
        if side.exists():
            side.unlink()
    shutil.copy2(archive, path)


def prune_backups(keep: int = 3) -> List[Path]:
    files = list_backups()
    keep = max(int(keep), 0)
    removable = files[: max(len(files) - keep, 0)]
    removed: List[Path] = []
    for path in removable:
        try:
            path.unlink()
            removed.append(path)
        except OSError:
            continue
    return removed
