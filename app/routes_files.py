"""Serves a stored upload to its own shop as original bytes; safe raster images
inline and every other kind as a nosniff attachment."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response

from app import db, files_store, security, uploads
from app.security import CurrentUser, get_current_user

router = APIRouter()

_PHOTO_TABLES = ("customer_photos", "tool_photos", "hire_photos", "return_photos", "damage_photos")


def find_file_row(database, shop_id: str, file_id: str) -> dict | None:
    for table in _PHOTO_TABLES:
        found = db.one(database, table, {"shop_id": shop_id, "file_id": file_id})
        if found is not None:
            return {"table": table, "row": found}
    return None


@router.get("/api/files/{file_id}")
def serve_file(file_id: str, user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_shop(user)
    database = db.get_db()
    found = find_file_row(database, shop_id, file_id)
    if found is None:
        raise HTTPException(status_code=404, detail="file not found")
    stored = files_store.retrieve_bytes(shop_id, file_id)
    if stored is None:
        raise HTTPException(status_code=404, detail="file not found")
    raw, stored_name = stored
    row = found["row"]
    filename = row.get("filename") or stored_name
    headers, content_type, inline = uploads.serve_headers(raw, filename)
    flag = "true" if inline else "false"
    headers["X-Inline"] = flag
    headers["Inline"] = flag
    headers["X-Filename"] = filename
    return Response(content=raw, media_type=content_type, headers=headers)
