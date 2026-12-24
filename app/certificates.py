"""Certificate upload, admin review, approval revocation, re-submission, list and read.

A contractor uploads a trade certificate or licence document; the real file is
hashed with SHA-256.  A named platform admin reviews each pending certificate
and approves or rejects it, attributed to the admin and recorded in the audit
trail.  When the contractor's required certificate set for a trade becomes fully
approved the governance approval record for that contractor party and trade is
recorded here.  A rejected or revoked certificate can be put right and sent
again under the same reference.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Request

from . import audit as audit_mod, config, db, rbac, security
from .adapters import evidence_verifier_adapter as evidence_adapter
from .adapters import governance_gate_adapter as governance_adapter
from .adapters import readiness_engine_adapter as readiness_adapter
from .models import (
    DECISIONS,
    TRADE_CATEGORIES,
    certificate_reply,
    conflict,
    forbidden,
    not_found,
    require_date,
    require_fixed,
    unprocessable,
)

router = APIRouter()


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def _fetch_cert(conn, certificate_id: str):
    return conn.execute("SELECT * FROM certificates WHERE certificate_id=?", (certificate_id,)).fetchone()


def _decode_document(raw: bytes) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1", errors="replace")


async def _parse_upload(request, *, require_fields: bool) -> dict:
    """Accept multipart form data (with a 'document' file) or a JSON body."""
    content_type = (request.headers.get("content-type") or "").lower()
    fields: dict = {}
    document_bytes = None
    filename = None
    if "multipart/form-data" in content_type or "application/x-www-form-urlencoded" in content_type:
        try:
            form = await request.form()
        except Exception:
            raise unprocessable("body", "multipart body could not be parsed")
        for name in ("trade_category", "certificate_type", "certificate_number", "expires_on"):
            value = form.get(name)
            if value is not None and not hasattr(value, "read"):
                fields[name] = str(value)
        doc = form.get("document")
        if doc is not None:
            if hasattr(doc, "read"):
                document_bytes = await doc.read()
                filename = getattr(doc, "filename", None) or "document"
            elif isinstance(doc, str):
                document_bytes = doc.encode("utf-8")
                filename = "document.txt"
        if document_bytes is not None:
            document_bytes = bytes(document_bytes)
    else:
        try:
            data = await request.json()
        except Exception:
            raise unprocessable("body", "request body must be multipart form data or valid JSON")
        if not isinstance(data, dict):
            raise unprocessable("body", "request body must be a JSON object")
        for name in ("trade_category", "certificate_type", "certificate_number", "expires_on"):
            if name in data and data[name] is not None:
                fields[name] = data[name]
        doc = data.get("document")
        if isinstance(doc, dict):
            content = doc.get("content", doc.get("text"))
            filename = doc.get("filename") or "document"
            if content is not None:
                document_bytes = str(content).encode("utf-8")
        elif isinstance(doc, str):
            document_bytes = doc.encode("utf-8")
            filename = filename or "document.txt"
    if require_fields:
        for name in ("trade_category", "certificate_type", "certificate_number", "expires_on"):
            value = fields.get(name)
            if value is None or (isinstance(value, str) and not value.strip()):
                raise unprocessable(name, "field is required")
    if document_bytes is None or len(document_bytes) == 0:
        raise unprocessable("document", "field is required: upload the certificate document file")
    text = _decode_document(document_bytes)
    return {
        "fields": fields,
        "document_bytes": document_bytes,
        "document_text": text,
        "document_filename": filename or "document",
    }


@router.post("/v1/certificates")
async def upload_certificate(request: Request):
    user = security.current_user(request)
    contractor_profile = security.require_party(user, "contractor")
    parsed = await _parse_upload(request, require_fields=True)
    fields = parsed["fields"]
    trade = require_fixed(fields.get("trade_category"), "trade_category", TRADE_CATEGORIES)
    cert_type = fields.get("certificate_type")
    if not isinstance(cert_type, str) or not cert_type.strip():
        raise unprocessable("certificate_type", "must be a non-empty string")
    cert_type = cert_type.strip()[:100]
    cert_number = fields.get("certificate_number")
    if not isinstance(cert_number, str) or not cert_number.strip():
        raise unprocessable("certificate_number", "must be a non-empty string")
    cert_number = cert_number.strip()[:120]
    expires_on = require_date(fields.get("expires_on"), "expires_on")
    sha256 = evidence_adapter.store_document(parsed["document_bytes"])["sha256"]
    with db.transaction() as conn:
        duplicate = conn.execute(
            "SELECT certificate_id FROM certificates WHERE contractor_profile_id=? "
            "AND certificate_number = ? COLLATE NOCASE",
            (contractor_profile, cert_number),
        ).fetchone()
        if duplicate:
            raise unprocessable("certificate_number",
                                "is already used by another certificate for this contractor")
        certificate_id = _new_id("crt")
        now = config.now_iso()
        conn.execute(
            "INSERT INTO certificates(certificate_id, contractor_profile_id, trade_category, certificate_type, "
            "certificate_number, expires_on, status, document_sha256, document_text, document_filename, version, "
            "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, 1, ?, ?)",
            (certificate_id, contractor_profile, trade, cert_type, cert_number, expires_on, sha256,
             parsed["document_text"][:20000], parsed["document_filename"][:255], now, now),
        )
        cert = _fetch_cert(conn, certificate_id)
        reply = certificate_reply(cert, detail=False)
        audit_mod.append(conn, user, "certificate.uploaded", "certificate", certificate_id,
                         before=None, after=certificate_reply(cert, detail=True))
    return reply


@router.post("/v1/certificates/{certificate_id}/review")
async def review_certificate(certificate_id: str, request: Request):
    user = security.current_user(request)
    security.require_role(user, "admin")
    from .models import read_json_object, require_fields, require_text
    data = await read_json_object(request)
    require_fields(data, ["decision", "reason"])
    decision = require_fixed(data.get("decision"), "decision", DECISIONS)
    reason = require_text(data, "reason", max_len=1000)
    with db.transaction() as conn:
        cert = _fetch_cert(conn, certificate_id)
        if not cert:
            raise not_found("certificate")
        if cert["status"] != "pending":
            raise conflict(f"certificate is {cert['status']}; only a pending certificate can be reviewed")
        now = config.now_iso()
        new_status = "approved" if decision == "approved" else "rejected"
        conn.execute(
            "UPDATE certificates SET status=?, reviewed_by_user_id=?, reviewed_at=?, reason=?, updated_at=? "
            "WHERE certificate_id=?",
            (new_status, user["user_id"], now, reason, now, certificate_id),
        )
        updated = _fetch_cert(conn, certificate_id)
        audit_mod.append(conn, user, f"certificate.{decision}", "certificate", certificate_id,
                         before={"status": "pending"},
                         after={"status": new_status, "reviewed_by_user_id": user["user_id"],
                                "reviewed_at": now, "reason": reason})
        if decision == "approved":
            readiness = readiness_adapter.evaluate(conn, cert["contractor_profile_id"], cert["trade_category"])
            if readiness["passed"]:
                governance_adapter.approve(conn, user, cert["contractor_profile_id"],
                                           cert["trade_category"],
                                           f"certificate set approved for {cert['trade_category']}")
        reply = {
            "certificate_id": certificate_id,
            "status": updated["status"],
            "reviewed_by_user_id": updated["reviewed_by_user_id"],
            "reviewed_at": updated["reviewed_at"],
            "reason": updated["reason"],
        }
    return reply


@router.post("/v1/certificates/{certificate_id}/revoke")
async def revoke_certificate(certificate_id: str, request: Request):
    user = security.current_user(request)
    security.require_role(user, "admin")
    from .models import read_json_object, require_fields, require_text
    data = await read_json_object(request)
    require_fields(data, ["reason"])
    reason = require_text(data, "reason", max_len=1000)
    with db.transaction() as conn:
        cert = _fetch_cert(conn, certificate_id)
        if not cert:
            raise not_found("certificate")
        if cert["status"] != "approved":
            raise conflict(f"certificate is {cert['status']}; only an approved certificate can be revoked")
        now = config.now_iso()
        conn.execute(
            "UPDATE certificates SET status='revoked', revoked_by_user_id=?, revoked_at=?, reason=?, updated_at=? "
            "WHERE certificate_id=?",
            (user["user_id"], now, reason, now, certificate_id),
        )
        audit_mod.append(conn, user, "certificate.revoked", "certificate", certificate_id,
                         before={"status": "approved"},
                         after={"status": "revoked", "reason": reason, "revoked_by_user_id": user["user_id"]})
        governance_adapter.withdraw(conn, user, cert["contractor_profile_id"], cert["trade_category"], reason)
    return {"certificate_id": certificate_id, "status": "revoked", "reason": reason,
            "revoked_by_user_id": user["user_id"]}


@router.post("/v1/certificates/{certificate_id}/resubmit")
async def resubmit_certificate(certificate_id: str, request: Request):
    user = security.current_user(request)
    parsed = await _parse_upload(request, require_fields=False)
    with db.transaction() as conn:
        cert = _fetch_cert(conn, certificate_id)
        if not cert:
            raise not_found("certificate")
        contractor_profile = security.party_id(user, "contractor")
        if not contractor_profile or cert["contractor_profile_id"] != contractor_profile:
            if rbac.is_admin(user):
                raise forbidden("only the certificate's contractor may resubmit it")
            raise not_found("certificate")
        if cert["status"] not in ("pending", "approved", "rejected", "revoked"):
            raise conflict(f"certificate is {cert['status']}; it cannot be resubmitted")
        sha256 = evidence_adapter.store_document(parsed["document_bytes"])["sha256"]
        new_version = int(cert["version"]) + 1
        now = config.now_iso()
        # A rejected, revoked or pending certificate goes back to pending review under
        # the same reference; an approved certificate keeps its approval while carrying
        # the corrected document as a new version.
        new_status = "approved" if cert["status"] == "approved" else "pending"
        conn.execute(
            "UPDATE certificates SET status=?, document_sha256=?, document_text=?, document_filename=?, "
            "version=?, updated_at=? WHERE certificate_id=?",
            (new_status, sha256, parsed["document_text"][:20000], parsed["document_filename"][:255],
             new_version, now, certificate_id),
        )
        updated = _fetch_cert(conn, certificate_id)
        audit_mod.append(conn, user, "certificate.resubmitted", "certificate", certificate_id,
                         before={"status": cert["status"], "version": cert["version"],
                                 "document_sha256": cert["document_sha256"]},
                         after={"status": new_status, "version": new_version, "document_sha256": sha256})
    return {
        "certificate_id": certificate_id,
        "status": updated["status"],
        "document_sha256": updated["document_sha256"],
        "version": updated["version"],
    }


@router.get("/v1/certificates")
def list_certificates(request: Request):
    user = security.current_user(request)
    if not rbac.is_admin(user) and not security.party_id(user, "contractor"):
        raise forbidden("certificates are visible to the contractor who owns them and to platform admins")
    with db.transaction() as conn:
        if rbac.is_admin(user):
            rbac.audit_admin_override(conn, user, "certificate", "*", "list")
        rows = rbac.visible_certificates(conn, user)
    return [certificate_reply(row, detail=False) for row in rows]


@router.get("/v1/certificates/{certificate_id}")
def read_certificate(certificate_id: str, request: Request):
    user = security.current_user(request)
    with db.transaction() as conn:
        cert = _fetch_cert(conn, certificate_id)
        if not cert or not rbac.can_view_certificate(user, cert):
            raise not_found("certificate")
        rbac.audit_admin_override(conn, user, "certificate", certificate_id, "read")
        reply = certificate_reply(cert, detail=True)
    return reply
