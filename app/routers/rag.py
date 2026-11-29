"""RAG ingest/query surface (empty until the operator supplies documents)."""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Body, Depends, Query
from fastapi.responses import JSONResponse

from app import dispatch, retrieval
from app.security import require_principal
from app.tenancy import Principal

router = APIRouter(prefix="/rag", tags=["rag"])


def _text_of(body: Dict[str, Any]) -> str:
    for key in ("text", "content", "paragraph", "document"):
        value = body.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return ""


@router.post("/ingest")
def ingest(
    payload: Dict[str, Any] = Body(default={}),
    principal: Principal = Depends(require_principal),
) -> Any:
    text = _text_of(payload if isinstance(payload, dict) else {})
    if not text:
        return JSONResponse(
            status_code=422,
            content={"ok": False, "error": "document text is required (text/content/paragraph)"},
        )
    document = retrieval.ingest(
        text,
        title=str(payload.get("title") or ""),
        tenant_id=principal.tenant_id,
    )
    return dispatch.result_envelope(
        {"ok": True, "document": document, "id": document["id"]},
        capability_id="rag_ingest",
        source="app.retrieval.ingest",
        layer="documents",
    )


@router.get("/query")
def query_get(
    q: str = Query(default=""),
    limit: int = Query(default=5, ge=1),
    principal: Principal = Depends(require_principal),
) -> Any:
    limit = max(1, min(50, limit))
    return _query_envelope(retrieval.query(q, tenant_id=principal.tenant_id, limit=limit))


@router.post("/query")
def query_post(
    payload: Dict[str, Any] = Body(default={}),
    principal: Principal = Depends(require_principal),
) -> Any:
    text = str((payload or {}).get("query") or (payload or {}).get("q") or "")
    try:
        limit = int((payload or {}).get("limit") or 5)
    except (TypeError, ValueError):
        return JSONResponse(
            status_code=422,
            content={"ok": False, "error": "limit must be an integer between 1 and 50"},
        )
    limit = max(1, min(50, limit))
    return _query_envelope(retrieval.query(text, tenant_id=principal.tenant_id, limit=limit))


def _query_envelope(body: Any) -> Any:
    if not isinstance(body, dict):
        return body
    label = body.get("authority")
    envelope = dispatch.result_envelope(
        body,
        capability_id="rag_query",
        source="app.retrieval.query",
        layer="documents",
    )
    if isinstance(label, str):
        envelope["authority_label"] = label
    return envelope
