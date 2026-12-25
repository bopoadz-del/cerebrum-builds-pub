from __future__ import annotations

from fastapi import APIRouter, Request

from app.errors import read_payload, require_fields
from app.roles import require_role
from app.security import current_user
from app.adapters import database_adapter as db
from app.services import report_service

router = APIRouter()


@router.post("/reports")
async def create_report(request: Request):
    user = current_user(request)
    require_role(user, "office_manager", "reporting_manager")
    data = await read_payload(request)
    require_fields(data, ["owner_id", "period", "idempotency_key"])
    return report_service.create(user, data)


@router.get("/reports")
def list_reports(request: Request):
    user = current_user(request)
    with db.connect() as conn:
        reports = report_service.list_for_user(conn, user)
    return {"reports": reports, "count": len(reports), "message": "monthly reports visible to the signed-in caller"}


@router.get("/reports/{report_id}")
def read_report(report_id: str, request: Request):
    user = current_user(request)
    with db.connect() as conn:
        return report_service.read(conn, user, report_id)
