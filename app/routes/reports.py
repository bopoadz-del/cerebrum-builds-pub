"""Audit query/verification, registers, summary dashboard and per-user layout routes."""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Query, Request

from .. import audit, dashboard, rbac, reports
from ..auth import get_identity, read_json
from ..errors import forbidden, require_fields
from ..store import store

router = APIRouter()


@router.get("/api/audit")
async def get_audit(request: Request, limit: int = Query(50), verify: bool = Query(False),
                    since: Optional[str] = Query(None)) -> dict[str, Any]:
    identity = get_identity(request)
    customer_id = rbac.require_customer(identity)
    limit = max(1, min(int(limit or 50), 1000))
    return audit.query(customer_id, limit=limit, since=since, verify=bool(verify))


@router.get("/api/registers")
async def get_registers(request: Request, register: Optional[str] = Query(None),
                        project_id: Optional[str] = Query(None), limit: int = Query(50)) -> dict[str, Any]:
    identity = get_identity(request)
    if not identity.customer_id:
        raise forbidden("no organisation is set up for this account yet")
    if not isinstance(register, str) or not register.strip():
        from ..errors import unprocessable
        raise unprocessable("register is required", "register")
    return reports.register_rows(identity, register, project_id, limit)


@router.get("/api/dashboard")
async def get_dashboard(request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    layout = dashboard.get_layout(identity.user_id)
    summary = reports.summary(identity) if identity.customer_id else {}
    return {"layout": layout, "summary": summary, "user_id": identity.user_id}


@router.put("/api/dashboard/layout")
async def put_dashboard_layout(request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    data = await read_json(request)
    require_fields(data, ["widget_ids", "columns"])
    result = dashboard.save_layout(identity.user_id, data["widget_ids"], data["columns"])
    audit.log(identity, "dashboard.layout_saved", resource_type="dashboard_layout", resource_id=identity.user_id,
              category="dashboard", details={"columns": data["columns"], "widget_ids": len(data["widget_ids"])})
    return result
