"""Backup and restore drill over the live SQLite database."""

from __future__ import annotations

import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import List

from app import store


def backup_root() -> Path:
    raw = (os.getenv("BACKUP_DIR") or "").strip()
    root = Path(raw) if raw else store.db_path().parent / "backups"
    return root


def create_backup() -> Path:
    root = backup_root()
    root.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    archive = root / ("platform-%s.db" % stamp)
    if store.db_path().exists():
        shutil.copy2(store.db_path(), archive)
    else:
        archive.write_bytes(b"")
    return archive


def wipe_database() -> None:
    path = store.db_path()
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(str(path) + suffix)
        if candidate.exists():
            candidate.unlink()


def restore_backup(archive: Path) -> None:
    archive = Path(archive)
    if not archive.exists():
        raise FileNotFoundError(str(archive))
    path = store.db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(archive, path)


def list_backups() -> List[Path]:
    root = backup_root()
    if not root.is_dir():
        return []
    return sorted(p for p in root.glob("platform-*.db") if p.is_file())


def prune_backups(keep: int = 3) -> List[Path]:
    backups = list_backups()
    removed: List[Path] = []
    for path in backups[:-keep] if keep > 0 else backups:
        try:
            path.unlink()
            removed.append(path)
        except OSError:
            continue
    return removed
