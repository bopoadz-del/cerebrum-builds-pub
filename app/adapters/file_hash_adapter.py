"""SHA-256 and size for uploads, only within the product's open folders."""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from app import config
from app.errors import ApiError


def sha256_bytes(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _allowed_roots() -> list[Path]:
    roots: list[Path] = []
    d = config.data_dir()
    try:
        roots.append(d.resolve())
    except Exception:  # noqa: BLE001
        roots.append(d)
    local = config.local_drive_root()
    if local:
        roots.append(Path(local).resolve())
    return roots


def is_allowed_path(path: str | Path) -> bool:
    try:
        resolved = Path(path).resolve()
    except Exception:  # noqa: BLE001
        return False
    for root in _allowed_roots():
        try:
            if resolved == root or root in resolved.parents:
                return True
        except Exception:  # noqa: BLE001
            continue
    return False


def digest_path(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    if not is_allowed_path(p):
        raise ApiError(403, "file hashing is limited to the product's data folder")
    if not p.is_file():
        raise ApiError(404, "file not found")
    data = p.read_bytes()
    return {"sha256": sha256_bytes(data), "size": len(data)}


def detect_truncated(declared_size: int | None, actual_size: int) -> bool:
    return declared_size is not None and int(declared_size) != int(actual_size)


def duplicate_flags(conn, tenant_id: str, sha256: str, exclude_file_id: str | None = None) -> dict[str, bool]:
    from app import schema
    from app.adapters import database_adapter as db
    rows = db.rows(
        conn.execute(
            schema.work_order_files.select().where(
                schema.work_order_files.c.tenant_id == tenant_id,
                schema.work_order_files.c.sha256 == sha256,
            )
        )
    )
    others = [r for r in rows if r["id"] != exclude_file_id]
    return {
        "duplicate_sha256": bool(others),
        "used_before": bool(others),
    }
