"""Backup, restore and retention for the SQLite database."""

from __future__ import annotations

import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import List

from app import store


def backup_root() -> Path:
    raw = os.getenv("BACKUP_DIR")
    if raw:
        return Path(raw)
    return Path(os.getenv("STORAGE_PATH") or "data") / "backups"


def _temp_target() -> Path:
    return store.db_path()


def list_backups() -> List[Path]:
    root = backup_root()
    if not root.is_dir():
        return []
    return sorted(root.glob("platform-*.db"))


def create_backup() -> Path:
    root = backup_root()
    root.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    target = root / ("platform-%s.db" % stamp)
    suffix = 1
    while target.exists():
        target = root / ("platform-%s-%d.db" % (stamp, suffix))
        suffix += 1
    source = _temp_target()
    if source.exists():
        shutil.copy2(source, target)
    else:
        target.write_bytes(b"")
    return target


def restore_backup(archive: Path) -> Path:
    archive = Path(archive)
    if not archive.is_file():
        raise FileNotFoundError(str(archive))
    dest = _temp_target()
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(archive, dest)
    return dest


def wipe_database() -> None:
    db = _temp_target()
    for suffix in ("", "-wal", "-shm"):
        path = Path(str(db) + suffix)
        try:
            path.unlink()
        except FileNotFoundError:
            pass


def prune_backups(keep: int = 30) -> List[Path]:
    keep = int(keep)
    backups = list_backups()
    if len(backups) <= keep:
        return []
    doomed = backups[: len(backups) - keep]
    for path in doomed:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
    return doomed
