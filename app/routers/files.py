from __future__ import annotations

import base64

from fastapi import APIRouter, Request

from app.errors import ApiError
from app.security import current_user
from app.adapters import database_adapter as db, file_storage_adapter as storage
from app.services import owner_scope

router = APIRouter()


@router.get("/files/{file_id}")
def get_file(file_id: str, request: Request):
    user = current_user(request)
    tenant = user["tenant_id"]
    with db.connect() as conn:
        row = storage.get_file(conn, tenant, file_id)
        if row is None or not owner_scope.file_visible(conn, tenant, user, row):
            raise ApiError(404, "file not found")
        row = storage.dynamic_flags(conn, row)
        content = storage.read_bytes(row)
    return {
        "file_id": row["id"],
        "filename": row["filename"],
        "content_type": row.get("content_type"),
        "size": row["size"],
        "sha256": row["sha256"],
        "content_base64": base64.b64encode(content).decode("ascii"),
        "duplicate_sha256": bool(row.get("duplicate_sha256")),
        "out_of_date": bool(row.get("out_of_date")),
        "used_before": bool(row.get("used_before")),
        "message": "file as uploaded; provenance and flags are shown beside it",
    }
