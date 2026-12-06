"""SQLite backup / restore / retention drill."""

from __future__ import annotations

import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import List

from app import db


def backup_root() -> Path:
    raw = os.getenv("BACKUP_DIR")
    if raw:
        return Path(raw)
    return Path(os.getenv("STORAGE_PATH") or ".") / "backups"


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def create_backup() -> Path:
    source = db.sqlite_path()
    root = backup_root()
    root.mkdir(parents=True, exist_ok=True)
    target = root / f"platform-{_stamp()}.db"
    if source.is_file():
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
    backups = list_backups()
    keep = max(0, int(keep))
    doomed = backups[:-keep] if keep else backups
    removed = []
    for path in doomed:
        try:
            path.unlink()
            removed.append(path)
        except OSError:
            pass
    return removed


def wipe_database() -> None:
    path = db.sqlite_path()
    if path.exists():
        path.unlink()


def restore_backup(archive: Path) -> Path:
    archive = Path(archive)
    target = db.sqlite_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(archive, target)
    return target
