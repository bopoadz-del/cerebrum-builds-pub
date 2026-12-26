"""Document library routes: upload, list, read, original download and passage search for project role holders."""
from __future__ import annotations

import mimetypes
import uuid
from typing import Any, Optional
from urllib.parse import quote

from fastapi import APIRouter, File, Form, Query, Request, UploadFile
from fastapi.responses import Response

from .. import audit, documents, rbac
from ..auth import get_identity
from ..config import get_settings
from ..errors import not_found, require_fixed, unprocessable
from ..files import retrieve_bytes
from ..store import store

router = APIRouter()


@router.post("/api/projects/{project_id}/documents")
async def upload_document(project_id: str, request: Request, file: UploadFile = File(...),
                          title: str = Form(...), document_type: str = Form(...),
                          idempotency_key: Optional[str] = Form(None)) -> dict[str, Any]:
    identity = get_identity(request)
    rbac.require_project(identity, project_id)
    rbac.require_project_access(identity, project_id)
    if document_type not in documents.DOCUMENT_TYPES:
        raise unprocessable(f"document_type must be one of: {', '.join(documents.DOCUMENT_TYPES)}", "document_type")
    if not isinstance(title, str) or not title.strip():
        raise unprocessable("title is required", "title")
    raw = await file.read()
    if not raw:
        raise unprocessable("file must not be empty", "file")
    if len(raw) > get_settings().max_upload_mb * 1024 * 1024:
        raise unprocessable("file is larger than the upload limit", "file")
    scope = f"documents.upload:{project_id}"
    from ..state import idempotent_get, idempotent_put
    if idempotency_key:
        existing = idempotent_get(store(), identity.customer_id, scope, idempotency_key)
        if existing is not None:
            return existing
    row = documents.create_document(identity.customer_id, project_id, title.strip(), document_type,
                                    file.filename or "document", raw, identity.user_id)
    result = {
        "document_id": row["id"], "title": row["title"], "document_type": row["document_type"],
        "page_count": row["page_count"], "pages_without_text": __import__("json").loads(row.get("pages_without_text_json") or "[]"),
        "indexed_passages": row["indexed_passages"], "sha256": row["sha256"], "storage_file_id": row["storage_file_id"],
        "text_incomplete": bool(row.get("incomplete_note")), "incomplete": row.get("incomplete_note"),
    }
    if idempotency_key:
        try:
            with store().transaction() as t:
                idempotent_put(t, identity.customer_id, scope, idempotency_key, result)
        except Exception:
            pass
    audit.log(identity, "document.uploaded", resource_type="document", resource_id=row["id"], project_id=project_id,
              category="document", details={"title": row["title"], "document_type": document_type,
                                            "sha256": row["sha256"], "indexed_passages": row["indexed_passages"]})
    return result


@router.get("/api/projects/{project_id}/documents")
async def list_documents(project_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    rbac.require_project(identity, project_id)
    rbac.require_project_access(identity, project_id)
    rows = store().read("documents", {"customer_id": identity.customer_id, "project_id": project_id}, order="uploaded_at")
    return {"documents": [documents.list_view(r) for r in rows], "count": len(rows)}


@router.get("/api/documents/{document_id}")
async def read_document(document_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    row = store().require_one("documents", document_id, identity.customer_id, "document")
    rbac.require_project_access(identity, row["project_id"])
    return documents.document_view(row)


@router.get("/api/documents/{document_id}/file")
async def download_document(document_id: str, request: Request, inline: bool = Query(False),
                            page: Optional[int] = Query(None), section: Optional[str] = Query(None)):
    identity = get_identity(request)
    row = store().require_one("documents", document_id, identity.customer_id, "document")
    rbac.require_project_access(identity, row["project_id"])
    raw = retrieve_bytes(identity.customer_id, "documents", row["storage_file_id"])
    filename = row.get("original_filename") or "document.bin"
    media = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    # inline lets a browser open the original at the cited page (#page=N) instead of downloading it.
    disposition = "inline" if (inline and media == "application/pdf") else "attachment"
    headers = {
        "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(filename)}",
        "X-Document-Sha256": row["sha256"],
    }
    if page is not None:
        headers["X-Citation-Page"] = str(max(1, int(page)))
    if section:
        headers["X-Citation-Section"] = section
    return Response(content=raw, media_type=media, headers=headers)


@router.get("/api/projects/{project_id}/documents/search")
async def search_documents(project_id: str, request: Request, q: Optional[str] = Query(None),
                           limit: int = Query(10)) -> dict[str, Any]:
    identity = get_identity(request)
    rbac.require_project(identity, project_id)
    rbac.require_project_access(identity, project_id)
    if not isinstance(q, str) or not q.strip():
        raise unprocessable("q is required", "q")
    results = documents.search_passages(identity.customer_id, project_id, q, limit)
    return {"results": results, "count": len(results)}
