"""Exports: CSV, PDF or Excel of one dataset for a chosen period and filters, signed-in team only."""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Body, Depends

from .. import clock
from .. import db as dbmod
from ..errors import bad_value, require_fields, require_text
from ..security import Context, get_context
from ..services import export_service

router = APIRouter()


@router.post("/api/exports")
def create_export(body: dict[str, Any] = Body(...), ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_fields(body, ("dataset", "format", "from_date", "to_date"))
    dataset = require_text(body.get("dataset"), "dataset")
    if dataset not in export_service.DATASETS:
        raise bad_value("dataset", f"must be one of {', '.join(export_service.DATASETS)}")
    fmt = require_text(body.get("format"), "format")
    if fmt not in export_service.FORMATS:
        raise bad_value("format", f"must be one of {', '.join(export_service.FORMATS)}")
    from_date = clock.parse_date(body.get("from_date"), "from_date")
    to_date = clock.parse_date(body.get("to_date"), "to_date")
    if to_date < from_date:
        raise bad_value("to_date", "the end date cannot be before the start date")
    state = body.get("state")
    if state is not None:
        state = require_text(state, "state")
        if state not in export_service.ALL_STATES:
            raise bad_value("state", "not a known state")
    area = body.get("area")
    if area is not None and not isinstance(area, str):
        raise bad_value("area", "must be text")
    reference = body.get("reference")
    if reference is not None and not isinstance(reference, str):
        raise bad_value("reference", "must be text")
    filters = {
        "from_date": from_date, "to_date": to_date,
        "area": area.strip() if isinstance(area, str) and area.strip() else None,
        "state": state,
        "reference": reference.strip() if isinstance(reference, str) and reference.strip() else None,
    }
    db = dbmod.ensure_initialized()
    return export_service.make_export(db, ctx, dataset, fmt, filters)


@router.get("/api/exports/{export_id}")
def read_export(export_id: int, ctx: Context = Depends(get_context)) -> dict[str, Any]:
    db = dbmod.ensure_initialized()
    return export_service.get_export(db, ctx, export_id)
