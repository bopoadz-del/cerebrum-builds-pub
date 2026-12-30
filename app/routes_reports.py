"""Monthly hires, late fees and damage XLSX or PDF and the shop CSV or PDF
export for the signed-in shop; manager and counter staff may run the monthly
report for their own shop and role; last corrections count, latest documents
only, VAT apart, XLSX numbers stay numeric, CSV cells are escaped against
formulas and dates use shop-local days."""

from __future__ import annotations

import re

from fastapi import APIRouter, Body, Depends, HTTPException

from app import audit_log, clock, db, documents, security
from app.security import CurrentUser, get_current_user

router = APIRouter()
_MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


@router.post("/api/reports/monthly")
def monthly_report(payload: dict = Body(...), user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "reports.read")
    fmt = security.fixed_choice(payload.get("format"), "format", ("xlsx", "pdf"))
    month_input = payload.get("month")
    if month_input is None or (isinstance(month_input, str) and not month_input.strip()):
        month = clock.today().strftime("%Y-%m")
    else:
        month = str(month_input).strip()
        if not _MONTH.fullmatch(month):
            raise security.unprocessable("Field 'month' must be a month such as 2026-12")
    database = db.get_db()
    doc = documents.monthly_document(database, shop_id, month, fmt, user.user_id, user.name)
    audit_log.record(shop_id, user.user_id, "report.monthly", "document", doc["document_id"], {"month": month, "format": fmt})
    return {
        "document_id": doc["document_id"],
        "file_name": doc["file_name"],
        "content_type": doc["content_type"],
        "sha256": doc["sha256"],
        "download_url": f"/api/documents/{doc['document_id']}/download",
    }


@router.post("/api/exports/data")
def data_export(payload: dict = Body(...), user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "reports.read")
    fmt = security.fixed_choice(payload.get("format"), "format", ("csv", "pdf"))
    database = db.get_db()
    doc = documents.export_document(database, shop_id, fmt, user.role, user.user_id)
    audit_log.record(shop_id, user.user_id, "export.data", "document", doc["document_id"], {"format": fmt, "role": user.role})
    return {
        "document_id": doc["document_id"],
        "file_name": doc["file_name"],
        "content_type": doc["content_type"],
        "sha256": doc["sha256"],
    }
