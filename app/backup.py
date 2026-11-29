"""Database backup and restore drill (SQLite file, single storage root)."""

from __future__ import annotations

import os
import re
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import List

from app import db

_STAMP = re.compile(r"platform-(\d{8}T\d{6}Z)\.db$")


def backup_root() -> Path:
    raw = (os.getenv("BACKUP_DIR") or "").strip()
    if raw:
        return Path(raw)
    storage = os.getenv("STORAGE_PATH") or "."
    return Path(storage) / "backups"


def _db_file() -> Path:
    return db.sqlite_path()


def create_backup() -> Path:
    root = backup_root()
    root.mkdir(parents=True, exist_ok=True)
    source = _db_file()
    if not source.exists():
        raise FileNotFoundError("no database to back up at %s" % source)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    target = root / ("platform-%s.db" % stamp)
    if db.backend_name() == "sqlite":
        # The database runs in WAL mode: copying the main file alone can miss
        # commits still in platform.db-wal. SQLite's backup API takes a
        # consistent snapshot while writers continue.
        src = sqlite3.connect(str(source))
        try:
            dst = sqlite3.connect(str(target))
            try:
                src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()
    else:
        shutil.copy2(source, target)
    return target


def list_backups() -> List[Path]:
    root = backup_root()
    if not root.is_dir():
        return []
    return sorted(
        (path for path in root.iterdir() if path.is_file() and _STAMP.search(path.name)),
        key=lambda path: path.name,
    )


def prune_backups(keep: int = 7) -> List[Path]:
    backups = list_backups()
    keep = max(0, int(keep))
    surplus = backups[:-keep] if keep else list(backups)
    removed: List[Path] = []
    for path in surplus:
        try:
            path.unlink()
            removed.append(path)
        except OSError:
            continue
    return removed


def wipe_database() -> None:
    path = _db_file()
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(str(path) + suffix)
        try:
            candidate.unlink()
        except FileNotFoundError:
            continue


def restore_backup(archive: Path | str) -> Path:
    source = Path(archive)
    if not source.is_file():
        raise FileNotFoundError("backup archive is missing: %s" % source)
    target = _db_file()
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    return target
