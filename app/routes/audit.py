"""Audit trail: verify the team hash chain and show one record's history to quality engineer or administrator."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from .. import db as dbmod
from ..adapters import audit as audit_adapter
from ..security import Context, get_context, require_roles
from ..services import records

router = APIRouter()


@router.post("/api/audit/verify")
def verify_chain(ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_roles(ctx, "quality_engineer")
    result = audit_adapter.verify(ctx.site_team_id)
    return {
        "verified": bool(result.get("verified")),
        "records_walked": int(result.get("records_walked") or 0),
        "violations": result.get("violations") or [],
    }


def _history(ctx: Context, resource_type: str, resource_id: Any) -> dict[str, Any]:
    require_roles(ctx, "quality_engineer")
    result = audit_adapter.query(ctx.site_team_id, resource_type=resource_type, resource_id=resource_id, limit=500)
    entries = result.get("events") or []
    return {"entries": entries, "count": len(entries)}


@router.get("/api/pours/{pour_id}/history")
def pour_history(pour_id: int, ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_roles(ctx, "quality_engineer")
    db = dbmod.ensure_initialized()
    records.get_pour(db, ctx, pour_id)
    return _history(ctx, "pour", pour_id)


@router.get("/api/non-conformances/{ncr_id}/history")
def ncr_history(ncr_id: int, ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_roles(ctx, "quality_engineer")
    db = dbmod.ensure_initialized()
    records.get_ncr(db, ctx, ncr_id)
    return _history(ctx, "non_conformance", ncr_id)


@router.get("/api/inspection-requests/{request_id}/history")
def request_history(request_id: int, ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_roles(ctx, "quality_engineer")
    db = dbmod.ensure_initialized()
    records.get_request(db, ctx, request_id)
    return _history(ctx, "inspection_request", request_id)


@router.get("/api/cylinder-tests/{test_id}/history")
def test_history(test_id: int, ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_roles(ctx, "quality_engineer")
    db = dbmod.ensure_initialized()
    records.get_test(db, ctx, test_id)
    return _history(ctx, "cylinder_test", test_id)
