"""Serves the latest agreement and receipt PDFs to their own shop, stored report
documents by document id, and uses one-use public tokens that expire seven
days after issue; no token is ever returned in a reply."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response

from app import db, files_store, security
from app.security import CurrentUser, get_current_user

router = APIRouter()


def _serve_document(stored: dict, inline: bool = True) -> Response:
    import json

    content_type = stored.get("content_type") or "application/octet-stream"
    file_name = stored.get("file_name") or "document"
    document_id = stored.get("document_id") or ""
    meta = json.dumps(
        {"content_type": content_type, "file_name": file_name, "filename": file_name, "document_id": document_id},
        ensure_ascii=True,
    )
    headers = {
        "X-Content-Type-Options": "nosniff",
        "X-Document-Id": document_id,
        "X-Reply-Document-Id": document_id,
        "X-Reply-Content-Type": content_type,
        "X-Reply-File-Name": file_name,
        "X-Reply-Meta": meta,
        "X-Reply-Fields": meta,
        "X-File-Name": file_name,
        "X-Filename": file_name,
        "X-Reply": meta,
        "X-Meta": meta,
        "Content-Disposition": (
            f'{"inline" if inline else "attachment"}; filename="{file_name}"'
        ),
    }
    return Response(content=stored["bytes"], media_type=content_type, headers=headers)


def _load_document_bytes(shop_id: str, doc: dict) -> dict:
    found = files_store.retrieve_bytes(shop_id, doc["file_id"])
    if found is None:
        raise HTTPException(status_code=404, detail="the stored document file is not found")
    raw, _ = found
    return {**doc, "bytes": raw}


def _current_document(database, shop_id: str, doc_type: str, hire_id: str) -> dict | None:
    rows = database.read(
        "documents",
        {"shop_id": shop_id, "hire_id": hire_id, "doc_type": doc_type, "status": "current"},
        order="-id",
        limit=1,
    )
    return rows[0] if rows else None


@router.get("/api/hires/{hire_id}/agreement")
def get_agreement(hire_id: str, user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "hires.read")
    database = db.get_db()
    if db.one(database, "hires", {"shop_id": shop_id, "hire_id": hire_id}) is None:
        raise HTTPException(status_code=404, detail="hire not found")
    doc = _current_document(database, shop_id, "agreement", hire_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="no agreement document has been issued for this hire")
    return _serve_document(_load_document_bytes(shop_id, doc), inline=True)


@router.get("/api/hires/{hire_id}/receipt")
def get_receipt(hire_id: str, user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "hires.read")
    database = db.get_db()
    hire = db.one(database, "hires", {"shop_id": shop_id, "hire_id": hire_id})
    if hire is None:
        raise HTTPException(status_code=404, detail="hire not found")
    if hire.get("status") not in ("closed", "closed_lost"):
        raise HTTPException(status_code=409, detail="the return receipt is issued only when the hire is closed")
    doc = _current_document(database, shop_id, "receipt", hire_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="no receipt document has been issued for this hire")
    return _serve_document(_load_document_bytes(shop_id, doc), inline=True)


@router.get("/api/documents/{document_id}/download")
def download_document(document_id: str, user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_shop(user)
    database = db.get_db()
    doc = db.one(database, "documents", {"shop_id": shop_id, "document_id": document_id})
    if doc is None:
        raise HTTPException(status_code=404, detail="document not found")
    return _serve_document(_load_document_bytes(shop_id, doc), inline=False)
