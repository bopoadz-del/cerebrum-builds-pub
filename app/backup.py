"""Backup / restore drill over the SQLite file under STORAGE_PATH."""

from __future__ import annotations

import os
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional


def backup_root() -> Path:
    raw = (os.getenv("BACKUP_DIR") or "").strip()
    if raw:
        return Path(raw)
    root = Path(os.getenv("STORAGE_PATH") or ".")
    return root / "backups"


def _db_path() -> Path:
    from app.store import db_path

    return db_path()


def create_backup() -> Path:
    root = backup_root()
    root.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    target = root / ("platform-%s.db" % stamp)
    source = _db_path()
    source.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(str(source))
    try:
        dst = sqlite3.connect(str(target))
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    return target


def wipe_database() -> None:
    path = _db_path()
    for candidate in (path, Path(str(path) + "-wal"), Path(str(path) + "-shm")):
        try:
            candidate.unlink()
        except FileNotFoundError:
            continue


def restore_backup(archive: Path) -> None:
    target = _db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(str(archive), str(target))


def list_backups() -> List[Path]:
    root = backup_root()
    if not root.is_dir():
        return []
    return sorted(p for p in root.glob("platform-*.db") if p.is_file())


def prune_backups(keep: int = 3) -> List[Path]:
    backups = list_backups()
    excess = backups[: max(0, len(backups) - int(keep))]
    removed: List[Path] = []
    for path in excess:
        try:
            path.unlink()
            removed.append(path)
        except OSError:
            continue
    return removed


def latest_backup() -> Optional[Path]:
    backups = list_backups()
    return backups[-1] if backups else None
