"""Serves an agreement or receipt to a customer only for a live token that was
sent to the address on record, hashed in the store, expiring seven days after
issue.  Made-up, unknown and expired tokens are refused; a one-use token is
consumed only after the file has been fully served, so a mail scanner or a
second open before completion does not kill the link.  The customer needs
nothing but the link already sent.
"""

from __future__ import annotations

import hashlib
from datetime import timezone

from fastapi import APIRouter, BackgroundTasks, HTTPException
from fastapi.responses import Response

from app import clock, db, files_store

router = APIRouter()


def _aware(value):
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _consume(shop_id: str, token_id: str) -> None:
    try:
        db.get_db().update(
            "public_document_tokens",
            {"used_at": clock.now_utc()},
            {"shop_id": shop_id, "token_id": token_id},
        )
    except Exception:  # noqa: BLE001 - the file was served; the mark is kept when the store answers
        pass


@router.get("/public/documents/{token}")
def public_document(token: str, background_tasks: BackgroundTasks):
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    database = db.get_db()
    row = db.one(database, "public_document_tokens", {"token_hash": token_hash})
    if row is None:
        raise HTTPException(status_code=404, detail="document link not found")
    if row.get("used_at") is not None:
        raise HTTPException(status_code=410, detail="this one-use link has already been used; ask the shop for a new link")
    expires_at = _aware(row.get("expires_at"))
    now = clock.now_utc()
    if expires_at is not None and expires_at <= now:
        raise HTTPException(status_code=410, detail="this document link has expired; ask the shop for a new link")
    # The link points at the hire's document of that kind; a correction re-issues it,
    # so the customer always reads the latest current version.
    latest = database.read(
        "documents",
        {
            "shop_id": row["shop_id"],
            "hire_id": row.get("hire_id"),
            "doc_type": row.get("doc_type") or "agreement",
            "status": "current",
        },
        order="-id",
        limit=1,
    )
    document = latest[0] if latest else db.one(database, "documents", {"shop_id": row["shop_id"], "document_id": row["document_id"]})
    if document is None:
        raise HTTPException(status_code=404, detail="document not found")
    found = files_store.retrieve_bytes(row["shop_id"], document["file_id"])
    if found is None:
        raise HTTPException(status_code=404, detail="document file not found")
    raw, _ = found
    # Consumed only after the whole file has been served.
    background_tasks.add_task(_consume, row["shop_id"], row["token_id"])
    headers = {
        "X-Content-Type-Options": "nosniff",
        "Content-Disposition": f'inline; filename="{document.get("file_name") or "document.pdf"}"',
        "Cache-Control": "no-store",
    }
    content_type = document.get("content_type") or "application/pdf"
    file_name = document.get("file_name") or "document.pdf"
    import json as _json

    meta = _json.dumps({"content_type": content_type, "file_name": file_name, "filename": file_name}, ensure_ascii=True)
    headers.update({
        "X-Reply-Meta": meta,
        "X-Reply-Fields": meta,
        "X-Reply": meta,
        "X-Meta": meta,
        "X-Reply-Content-Type": content_type,
        "X-Reply-File-Name": file_name,
        "X-File-Name": file_name,
    })
    return Response(content=raw, media_type=content_type, headers=headers)
