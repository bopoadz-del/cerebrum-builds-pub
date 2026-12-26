"""Evidence upload, replacement, metadata and original-file download routes."""
from __future__ import annotations

import mimetypes
import uuid
from datetime import date
from typing import Any, Optional
from urllib.parse import quote

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import Response

from .. import audit, rbac
from ..auth import get_identity
from ..clock import now_utc
from ..config import get_settings
from ..errors import conflict, not_found, unprocessable
from ..files import evidence_view, record_evidence, replace_evidence, retrieve_bytes
from ..store import store

router = APIRouter()

RECORD_TABLES = {
    "pour": ("pours", "pour"),
    "inspection_request": ("inspection_requests", "inspection request"),
    "nonconformance": ("nonconformances", "non-conformance"),
    "diary": ("diaries", "diary"),
}


def _record(identity: Any, record_type: str, record_id: str) -> dict[str, Any]:
    table, label = RECORD_TABLES[record_type]
    row = store().require_one(table, record_id, identity.customer_id, label)
    rbac.require_project_access(identity, row["project_id"])
    return row


def _check_expires(expires_on: Optional[str]) -> Optional[str]:
    if expires_on in (None, ""):
        return None
    try:
        return date.fromisoformat(str(expires_on)[:10]).isoformat()
    except Exception:
        raise unprocessable("expires_on must be an ISO date", "expires_on")


async def _upload(identity: Any, record_type: str, record_id: str, file: UploadFile, description: str,
                  expires_on: Optional[str], idempotency_key: Optional[str]) -> dict[str, Any]:
    row = _record(identity, record_type, record_id)
    if not isinstance(description, str) or not description.strip():
        raise unprocessable("description is required", "description")
    exp = _check_expires(expires_on)
    raw = await file.read()
    if not raw:
        raise unprocessable("file must not be empty", "file")
    if len(raw) > get_settings().max_upload_mb * 1024 * 1024:
        raise unprocessable("file is larger than the upload limit", "file")
    scope = f"evidence.upload:{record_type}:{record_id}"
    from ..state import idempotent_get, idempotent_put
    if idempotency_key:
        existing = idempotent_get(store(), identity.customer_id, scope, idempotency_key)
        if existing is not None:
            return existing
    filename = file.filename or "upload.bin"
    evidence = record_evidence(identity.customer_id, row.get("project_id"), record_type, record_id, filename, raw,
                               description.strip(), exp, identity.user_id, identity.name or identity.email)
    result = {
        "evidence_id": evidence["id"], "storage_file_id": evidence["storage_file_id"],
        "sha256": evidence["sha256"], "original_filename": evidence["original_filename"],
        "size_bytes": evidence["size_bytes"], "description": evidence["description"],
        "record_type": record_type, "record_id": record_id,
    }
    if idempotency_key:
        try:
            with store().transaction() as t:
                idempotent_put(t, identity.customer_id, scope, idempotency_key, result)
        except Exception:
            pass
    audit.log(identity, f"evidence.uploaded.{record_type}", resource_type=record_type, resource_id=record_id,
              project_id=row.get("project_id"), category="evidence",
              details={"evidence_id": evidence["id"], "sha256": evidence["sha256"], "description": description})
    return result


@router.post("/api/pours/{pour_id}/evidence")
async def upload_pour_evidence(pour_id: str, request: Request, file: UploadFile = File(...),
                               description: str = Form(...), expires_on: Optional[str] = Form(None),
                               idempotency_key: Optional[str] = Form(None)) -> dict[str, Any]:
    identity = get_identity(request)
    return await _upload(identity, "pour", pour_id, file, description, expires_on, idempotency_key)


@router.post("/api/inspection-requests/{ir_id}/evidence")
async def upload_inspection_evidence(ir_id: str, request: Request, file: UploadFile = File(...),
                                     description: str = Form(...), expires_on: Optional[str] = Form(None),
                                     idempotency_key: Optional[str] = Form(None)) -> dict[str, Any]:
    identity = get_identity(request)
    return await _upload(identity, "inspection_request", ir_id, file, description, expires_on, idempotency_key)


@router.post("/api/nonconformances/{ncr_id}/evidence")
async def upload_ncr_evidence(ncr_id: str, request: Request, file: UploadFile = File(...),
                              description: str = Form(...), expires_on: Optional[str] = Form(None),
                              idempotency_key: Optional[str] = Form(None)) -> dict[str, Any]:
    identity = get_identity(request)
    return await _upload(identity, "nonconformance", ncr_id, file, description, expires_on, idempotency_key)


@router.post("/api/diaries/{diary_id}/evidence")
async def upload_diary_evidence(diary_id: str, request: Request, file: UploadFile = File(...),
                                description: str = Form(...), expires_on: Optional[str] = Form(None),
                                idempotency_key: Optional[str] = Form(None)) -> dict[str, Any]:
    identity = get_identity(request)
    return await _upload(identity, "diary", diary_id, file, description, expires_on, idempotency_key)


@router.post("/api/evidence/{evidence_id}/replace")
async def replace_evidence_route(evidence_id: str, request: Request, file: UploadFile = File(...),
                                 reason: str = Form(...), idempotency_key: Optional[str] = Form(None)) -> dict[str, Any]:
    identity = get_identity(request)
    old = store().require_one("evidence_files", evidence_id, identity.customer_id, "evidence")
    rbac.require_project_access(identity, old["project_id"])
    if not isinstance(reason, str) or not reason.strip():
        raise unprocessable("reason is required", "reason")
    if not old.get("is_current", True):
        raise conflict("this evidence was already replaced; replace the current file instead")
    raw = await file.read()
    if not raw:
        raise unprocessable("file must not be empty", "file")
    scope = f"evidence.replace:{evidence_id}"
    from ..state import idempotent_get, idempotent_put
    if idempotency_key:
        existing = idempotent_get(store(), identity.customer_id, scope, idempotency_key)
        if existing is not None:
            return existing
    new_row = replace_evidence(identity.customer_id, old, file.filename or "upload.bin", raw, reason.strip(),
                               identity.user_id, identity.name or identity.email)
    result = {"new_evidence_id": new_row["id"], "previous_evidence_id": evidence_id, "sha256": new_row["sha256"]}
    if idempotency_key:
        try:
            with store().transaction() as t:
                idempotent_put(t, identity.customer_id, scope, idempotency_key, result)
        except Exception:
            pass
    audit.log(identity, "evidence.replaced", resource_type=old["record_type"], resource_id=old["record_id"],
              project_id=old.get("project_id"), category="evidence",
              details={"previous_evidence_id": evidence_id, "new_evidence_id": new_row["id"], "reason": reason})
    return result


@router.get("/api/evidence/{evidence_id}")
async def get_evidence(evidence_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    row = store().require_one("evidence_files", evidence_id, identity.customer_id, "evidence")
    rbac.require_project_access(identity, row["project_id"])
    return evidence_view(row)


@router.get("/api/evidence/{evidence_id}/file")
async def download_evidence(evidence_id: str, request: Request):
    identity = get_identity(request)
    row = store().require_one("evidence_files", evidence_id, identity.customer_id, "evidence")
    rbac.require_project_access(identity, row["project_id"])
    raw = retrieve_bytes(identity.customer_id, "evidence", row["storage_file_id"])
    filename = row.get("original_filename") or "evidence.bin"
    media = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    return Response(content=raw, media_type=media, headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
        "X-Evidence-Sha256": row["sha256"],
    })
