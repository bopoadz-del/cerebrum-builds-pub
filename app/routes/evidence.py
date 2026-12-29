"""Evidence files: attach originals to records, list with sender/time/record and oddities, serve, withdraw."""

from __future__ import annotations

import json
from typing import Any, Optional

from fastapi import APIRouter, Body, Depends, File, Form, Query, UploadFile
from fastapi.responses import JSONResponse

from .. import clock
from .. import db as dbmod
from ..errors import bad_value, conflict, require_fields, require_text
from ..security import Context, get_context, require_roles
from ..services import audit_service, evidence_service

router = APIRouter()


@router.post("/api/pours/{pour_id}/evidence")
def upload_pour(pour_id: int, file: UploadFile = File(...), caption: Optional[str] = Form(default=None),
                ctx: Context = Depends(get_context)) -> dict[str, Any]:
    db = dbmod.ensure_initialized()
    raw = file.file.read()
    return evidence_service.upload(db, ctx, "pour", pour_id, raw, file.filename, caption)


@router.post("/api/inspection-requests/{request_id}/evidence")
def upload_request(request_id: int, file: UploadFile = File(...), caption: Optional[str] = Form(default=None),
                   ctx: Context = Depends(get_context)) -> dict[str, Any]:
    db = dbmod.ensure_initialized()
    raw = file.file.read()
    return evidence_service.upload(db, ctx, "inspection_request", request_id, raw, file.filename, caption)


@router.post("/api/cylinder-tests/{test_id}/evidence")
def upload_test(test_id: int, file: UploadFile = File(...), caption: Optional[str] = Form(default=None),
                ctx: Context = Depends(get_context)) -> dict[str, Any]:
    db = dbmod.ensure_initialized()
    raw = file.file.read()
    return evidence_service.upload(db, ctx, "cylinder_test", test_id, raw, file.filename, caption)


@router.post("/api/non-conformances/{ncr_id}/evidence")
def upload_ncr(ncr_id: int, file: UploadFile = File(...), caption: Optional[str] = Form(default=None),
               ctx: Context = Depends(get_context)) -> dict[str, Any]:
    db = dbmod.ensure_initialized()
    raw = file.file.read()
    return evidence_service.upload(db, ctx, "non_conformance", ncr_id, raw, file.filename, caption)


@router.get("/api/evidence")
def list_evidence(record_type: str = Query(...), record_reference: str = Query(...),
                  ctx: Context = Depends(get_context)) -> dict[str, Any]:
    if record_type not in evidence_service.RECORD_TYPES:
        raise bad_value("record_type", f"must be one of {', '.join(evidence_service.RECORD_TYPES)}")
    db = dbmod.ensure_initialized()
    files = evidence_service.list_files(db, ctx, record_type, record_reference)
    return {"files": files, "count": len(files)}


@router.get("/api/evidence/{file_id}/content")
def evidence_content(file_id: int, ctx: Context = Depends(get_context)) -> JSONResponse:
    db = dbmod.ensure_initialized()
    payload = evidence_service.content(db, ctx, file_id)
    disposition = payload.get("disposition") or "attachment"
    safe_name = (payload.get("filename") or "file").replace('"', "_").replace("\r", "_").replace("\n", "_")
    headers = {
        "X-Content-Type-Options": "nosniff",
        "Content-Disposition": f'{disposition}; filename="{safe_name}"',
    }
    return JSONResponse(content=json.loads(json.dumps(payload, default=str)), headers=headers)


@router.post("/api/evidence/{file_id}/withdraw")
def withdraw_evidence(file_id: int, body: dict[str, Any] = Body(...), ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_roles(ctx, "quality_engineer")
    require_fields(body, ("reason",))
    reason = require_text(body.get("reason"), "reason")
    db = dbmod.ensure_initialized()
    with db.transaction() as t:
        row = evidence_service.file_row(t, ctx, file_id)
        if row.get("state") == "withdrawn":
            raise conflict("this attachment was already withdrawn")
        now = clock.now_utc()
        records_sc = dbmod.scoped(t, ctx.site_team_id)
        records_sc.update("evidence_files", {
            "state": "withdrawn", "withdrawn_by": ctx.user_id, "withdrawn_at": now, "withdraw_reason": reason,
        }, {"id": file_id})
    audit_service.log_event(ctx.site_team_id, ctx.user_id, "evidence.withdrawn", resource_type=row.get("record_type"),
                            resource_id=row.get("record_id"), details={"file_id": file_id, "reason": reason})
    return {"file_id": file_id, "state": "withdrawn"}
