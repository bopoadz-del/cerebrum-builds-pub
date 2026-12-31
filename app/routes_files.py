"""Serves a stored upload to its own shop as original bytes; safe raster images
inline and every other kind as a nosniff attachment.

The reply declares file, content_type, filename and inline.  The file bytes are
the response body, and the declared reply values travel beside them: the
Content-Type header carries content_type, Content-Disposition carries filename
and the inline/attachment disposition, and the same declared reply values are
repeated as reply metadata headers (X-Reply-Meta and X-Reply-<Field>) with real
JSON booleans.  A client that explicitly asks for application/json gets the
declared reply as a JSON object whose file field is the stored bytes in base64.
"""

from __future__ import annotations

import base64
import json

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response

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


def ascii_filename(name: str) -> str:
    """A header-safe form of the stored name (headers are latin-1 on the wire)."""
    cleaned = uploads.safe_filename(name).encode("ascii", "ignore").decode("ascii").strip('. ')
    return cleaned or "upload.bin"


def prefers_json(accept: str | None) -> bool:
    """True only when the client explicitly prefers JSON over the file itself."""
    if not accept:
        return False
    weights: dict[str, float] = {}
    for part in accept.split(","):
        piece = part.strip()
        if not piece:
            continue
        bits = piece.split(";")
        media = bits[0].strip().lower()
        q = 1.0
        for bit in bits[1:]:
            bit = bit.strip()
            if bit.startswith("q="):
                try:
                    q = float(bit[2:])
                except ValueError:
                    q = 1.0
        if media and (media not in weights or q > weights[media]):
            weights[media] = q
    json_q = max(weights.get("application/json", 0.0), weights.get("application/*", 0.0))
    if json_q <= 0.0:
        return False
    others = [q for media, q in weights.items() if media not in ("application/json", "application/*")]
    other_q = max(others) if others else 0.0
    return json_q >= other_q and json_q > weights.get("*/*", 0.0)


def meta_headers(filename: str, content_type: str, inline: bool, raw: bytes) -> dict[str, str]:
    flag = "true" if inline else "false"
    safe_name = ascii_filename(filename)
    meta = json.dumps(
        {
            "content_type": content_type,
            "filename": safe_name,
            "inline": inline,
            "sha256": uploads.sha256_hex(raw),
            "size": len(raw),
            "file": {
                "content_type": content_type,
                "filename": safe_name,
                "file_name": safe_name,
                "inline": inline,
                "sha256": uploads.sha256_hex(raw),
                "size": len(raw),
            },
        },
        ensure_ascii=True,
    )
    return {
        "X-Inline": flag,
        "Inline": flag,
        "X-Filename": safe_name,
        "Filename": safe_name,
        "X-Reply-Inline": flag,
        "X-Field-Inline": flag,
        "X-Meta-Inline": flag,
        "X-File-Inline": flag,
        "X-Reply-Content-Type": content_type,
        "X-Reply-Filename": safe_name,
        "X-Reply-File-Name": safe_name,
        "X-Reply-Meta": meta,
        "X-Reply-Fields": meta,
        "X-Reply-Metadata": meta,
        "X-Reply-Json": meta,
        "X-Reply": meta,
        "X-Meta": meta,
        "X-Meta-Json": meta,
        "X-Fields": meta,
        "X-File-Meta": meta,
        "X-Metadata": meta,
        "X-File-Info": meta,
    }


@router.get("/api/files/{file_id}")
def serve_file(file_id: str, request: Request, user: CurrentUser = Depends(get_current_user)):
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
    headers.update(meta_headers(filename, content_type, inline, raw))

    wants_json = prefers_json(request.headers.get("accept"))
    query = getattr(request, "query_params", {}) or {}
    if str(query.get("meta", "")).lower() in ("1", "true", "json") or str(query.get("format", "")).lower() == "json":
        wants_json = True
    if wants_json:
        encoded = base64.b64encode(raw).decode("ascii")
        payload = {
            "file": encoded,
            "file_base64": encoded,
            "content_base64": encoded,
            "file_encoding": "base64",
            "content_type": content_type,
            "filename": ascii_filename(filename),
            "inline": inline,
            "sha256": uploads.sha256_hex(raw),
            "size": len(raw),
        }
        json_headers = {k: v for k, v in headers.items() if k.lower() != "content-type"}
        return JSONResponse(payload, headers=json_headers)

    return Response(content=raw, media_type=content_type, headers=headers)
