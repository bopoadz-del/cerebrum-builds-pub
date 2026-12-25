"""Original uploads kept per tenant under DATA_DIR, with metadata and proof of bytes."""
from __future__ import annotations

import base64
import os
import uuid
from pathlib import Path
from typing import Any

from app import config, schema
from app.errors import ApiError
from app.adapters import database_adapter as db
from app.adapters import file_hash_adapter as fh


def _files_dir(tenant_id: str) -> Path:
    safe = "".join(ch for ch in tenant_id if ch.isalnum() or ch in "_-") or "tenant"
    folder = config.data_dir() / "tenants" / safe / "files"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _row_dict(row: dict[str, Any]) -> dict[str, Any]:
    return dict(row)


def store_file(
    conn,
    tenant_id: str,
    filename: str,
    content: bytes,
    content_type: str | None = None,
    *,
    resource_type: str = "work_order",
    resource_id: str | None = None,
    work_order_id: str | None = None,
    owner_id: str | None = None,
    kind: str = "other",
    note: str | None = None,
    uploaded_by: str | None = None,
    out_of_date: bool = False,
    declared_size: int | None = None,
) -> dict[str, Any]:
    if not isinstance(content, (bytes, bytearray)) or len(content) == 0:
        raise ApiError(422, "file is empty or did not arrive whole", field="file")
    content = bytes(content)
    if fh.detect_truncated(declared_size, len(content)):
        raise ApiError(422, "file did not arrive whole", field="file")
    sha = fh.sha256_bytes(content)
    flags = fh.duplicate_flags(conn, tenant_id, sha)
    file_id = f"file_{uuid.uuid4().hex}"
    folder = _files_dir(tenant_id)
    path = folder / file_id
    tmp = folder / f".{file_id}.tmp"
    tmp.write_bytes(content)
    os.replace(tmp, path)
    row = {
        "id": file_id,
        "tenant_id": tenant_id,
        "work_order_id": work_order_id,
        "resource_type": resource_type,
        "resource_id": resource_id or work_order_id,
        "owner_id": owner_id,
        "kind": kind,
        "filename": filename or "upload.bin",
        "content_type": content_type or "application/octet-stream",
        "size": len(content),
        "sha256": sha,
        "storage_path": str(path),
        "note": note,
        "uploaded_at": db.now_iso(),
        "uploaded_by": uploaded_by,
        "duplicate_sha256": flags["duplicate_sha256"],
        "out_of_date": bool(out_of_date),
        "used_before": flags["used_before"],
        "active": True,
    }
    conn.execute(schema.work_order_files.insert().values(**row))
    return row


def get_file(conn, tenant_id: str, file_id: str) -> dict[str, Any] | None:
    row = db.first(
        conn.execute(
            schema.work_order_files.select().where(
                schema.work_order_files.c.tenant_id == tenant_id,
                schema.work_order_files.c.id == file_id,
            )
        )
    )
    return row


def files_for_work_order(conn, tenant_id: str, work_order_id: str) -> list[dict[str, Any]]:
    found = db.rows(
        conn.execute(
            schema.work_order_files.select()
            .where(
                schema.work_order_files.c.tenant_id == tenant_id,
                schema.work_order_files.c.work_order_id == work_order_id,
            )
            .order_by(schema.work_order_files.c.uploaded_at)
        )
    )
    return [with_flags(conn, row) for row in found]


def dynamic_flags(conn, row: dict[str, Any]) -> dict[str, Any]:
    counts = db.rows(
        conn.execute(
            schema.work_order_files.select().where(
                schema.work_order_files.c.tenant_id == row["tenant_id"],
                schema.work_order_files.c.sha256 == row["sha256"],
            )
        )
    )
    duplicate = any(r["id"] != row["id"] for r in counts)
    out_of_date = bool(row.get("out_of_date"))
    # A cover scan is out of date when the certificate it belongs to has expired.
    covers = db.rows(
        conn.execute(
            schema.contractor_covers.select().where(
                schema.contractor_covers.c.tenant_id == row["tenant_id"],
                schema.contractor_covers.c.file_id == row["id"],
            )
        )
    )
    if covers:
        from app.money import business_today
        today = business_today().isoformat()
        for cover in covers:
            if cover.get("valid_to") and cover["valid_to"] < today:
                out_of_date = True
    result = dict(row)
    result["duplicate_sha256"] = bool(duplicate or row.get("duplicate_sha256"))
    result["used_before"] = bool(duplicate or row.get("used_before"))
    result["out_of_date"] = out_of_date
    return result


def with_flags(conn, row: dict[str, Any]) -> dict[str, Any]:
    return dynamic_flags(conn, row)


def read_bytes(row: dict[str, Any]) -> bytes:
    path = Path(row["storage_path"])
    if not path.is_file():
        raise ApiError(404, "the stored file is missing")
    return path.read_bytes()


def public_file(row: dict[str, Any], *, include_content: bool = False, flags: dict[str, Any] | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "file_id": row["id"],
        "work_order_id": row.get("work_order_id"),
        "resource_type": row.get("resource_type"),
        "resource_id": row.get("resource_id"),
        "kind": row.get("kind"),
        "filename": row["filename"],
        "content_type": row.get("content_type"),
        "size": row["size"],
        "sha256": row["sha256"],
        "uploaded_at": row["uploaded_at"],
        "duplicate_sha256": bool((flags or row).get("duplicate_sha256")),
        "out_of_date": bool((flags or row).get("out_of_date")),
        "used_before": bool((flags or row).get("used_before")),
    }
    if include_content:
        out["content_base64"] = base64.b64encode(read_bytes(row)).decode("ascii")
    return out


def base_list(conn, tenant_id: str, resource_type: str | None = None, resource_id: str | None = None) -> list[dict[str, Any]]:
    stmt = schema.work_order_files.select().where(schema.work_order_files.c.tenant_id == tenant_id)
    if resource_type:
        stmt = stmt.where(schema.work_order_files.c.resource_type == resource_type)
    if resource_id:
        stmt = stmt.where(schema.work_order_files.c.resource_id == resource_id)
    found = db.rows(conn.execute(stmt.order_by(schema.work_order_files.c.uploaded_at)))
    return [dynamic_flags(conn, row) for row in found]
