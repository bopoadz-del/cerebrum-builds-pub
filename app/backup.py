"""Backup, restore and retention for the platform database.

A backup is a consistent copy of the database file taken while WAL is
checkpointed; a restore replaces the file and the process re-runs migrations.
Retention keeps the newest N backups, judged by the timestamp in the name.
"""

from __future__ import annotations

import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

from app import db

PREFIX = "platform"
STAMP = "%Y%m%dT%H%M%SZ"
DEFAULT_KEEP = 7


def backup_root() -> Path:
    raw = (os.getenv("BACKUP_DIR") or "").strip()
    if raw:
        return Path(raw)
    return db.storage_root() / "backups"


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime(STAMP)


def list_backups() -> list[Path]:
    root = backup_root()
    if not root.is_dir():
        return []
    return sorted(p for p in root.glob(f"{PREFIX}-*.db") if p.is_file())


def create_backup() -> Path:
    if db.backend_name() != "sqlite":
        raise RuntimeError("file backup applies to the SQLite deployment")
    root = backup_root()
    root.mkdir(parents=True, exist_ok=True)
    source = db.sqlite_path()
    if not source.is_file():
        raise FileNotFoundError(f"database file missing: {source}")
    target = root / f"{PREFIX}-{_stamp()}.db"
    if db.backend_name() == "sqlite":
        conn = db.connect()
        try:
            conn.execute("PRAGMA wal_checkpoint(FULL)")
            conn.commit()
        finally:
            conn.close()
    shutil.copy2(source, target)
    return target


def restore_backup(path: str | Path) -> Path:
    if db.backend_name() != "sqlite":
        raise RuntimeError("file restore applies to the SQLite deployment")
    source = Path(path)
    if not source.is_file():
        raise FileNotFoundError(f"backup missing: {source}")
    target = db.sqlite_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    for suffix in ("-wal", "-shm"):
        sidecar = Path(str(target) + suffix)
        if sidecar.exists():
            sidecar.unlink()
    shutil.copy2(source, target)
    return target


def prune_backups(keep: int = DEFAULT_KEEP) -> list[Path]:
    backups = list_backups()
    if keep < 0:
        keep = 0
    older = backups[:-keep] if keep else backups
    removed: list[Path] = []
    for path in older:
        try:
            path.unlink()
            removed.append(path)
        except OSError:
            continue
    return removed
