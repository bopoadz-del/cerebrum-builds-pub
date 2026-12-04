"""Backup, restore and retention for the SQLite platform file.

A backup is taken through SQLite's own backup API, so the copy is consistent
while the service is running. Restore replaces the live file. Nothing here
touches a Postgres deployment: DATABASE_URL deployments back up with their
provider's tooling.
"""

from __future__ import annotations

import os
import sqlite3
import time
from pathlib import Path
from typing import List

from app import db, store


def backup_root() -> Path:
    raw = os.environ.get("BACKUP_DIR")
    if raw:
        return Path(raw)
    return db.storage_root() / "backups"


def _stamp() -> str:
    return time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())


def create_backup() -> Path:
    root = backup_root()
    root.mkdir(parents=True, exist_ok=True)
    target = root / ("platform-%s.db" % _stamp())
    source = store.connect()
    try:
        dest = sqlite3.connect(str(target))
        try:
            source.backup(dest)
            dest.commit()
        finally:
            dest.close()
    finally:
        source.close()
    return target


def list_backups() -> List[Path]:
    root = backup_root()
    if not root.is_dir():
        return []
    return sorted(p for p in root.glob("platform-*.db") if p.is_file())


def prune_backups(keep: int = 3) -> List[Path]:
    backups = list_backups()
    doomed = backups[: max(0, len(backups) - max(0, int(keep)))]
    removed: List[Path] = []
    for path in doomed:
        try:
            path.unlink()
            removed.append(path)
        except OSError:
            continue
    return removed


def wipe_database() -> None:
    path = store.db_path()
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(str(path) + suffix)
        if candidate.exists():
            candidate.unlink()


def restore_backup(archive: Path) -> Path:
    archive = Path(archive)
    if not archive.is_file():
        raise FileNotFoundError(str(archive))
    target = store.db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    for suffix in ("-wal", "-shm"):
        side = Path(str(target) + suffix)
        if side.exists():
            side.unlink()
    source = sqlite3.connect(str(archive))
    try:
        dest = sqlite3.connect(str(target))
        try:
            source.backup(dest)
            dest.commit()
        finally:
            dest.close()
    finally:
        source.close()
    return target
