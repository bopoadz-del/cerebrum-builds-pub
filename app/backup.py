"""SQLite backup, wipe and restore on the one persistence root."""

from __future__ import annotations

import datetime as _dt
import os
import shutil
from pathlib import Path

from app import store

PREFIX = "platform-"


def backup_root() -> Path:
    raw = os.environ.get("BACKUP_DIR")
    if raw:
        return Path(raw)
    return store.db_path().parent / "backups"


def create_backup() -> Path:
    root = backup_root()
    root.mkdir(parents=True, exist_ok=True)
    stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    target = root / f"{PREFIX}{stamp}.db"
    source = store.db_path()
    if source.exists():
        shutil.copy2(source, target)
    else:
        target.write_bytes(b"")
    return target


def wipe_database() -> None:
    path = store.db_path()
    for candidate in (path, Path(str(path) + "-wal"), Path(str(path) + "-shm")):
        try:
            candidate.unlink()
        except FileNotFoundError:
            pass


def restore_backup(archive: Path) -> None:
    archive = Path(archive)
    if not archive.is_file():
        raise FileNotFoundError(str(archive))
    target = store.db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(archive, target)


def list_backups():
    root = backup_root()
    if not root.is_dir():
        return []
    return sorted(p for p in root.glob(PREFIX + "*.db") if p.is_file())


def prune_backups(keep: int = 5):
    files = list_backups()
    doomed = files[:-keep] if keep > 0 else files
    for path in doomed:
        try:
            path.unlink()
        except OSError:
            pass
    return [p.name for p in doomed]
