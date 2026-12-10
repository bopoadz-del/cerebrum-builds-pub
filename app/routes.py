"""HTTP routes over the capability actions.

Every capability is a one-record POST/GET surface.  The route owns
persistence (tenant-scoped save); the handler owns the domain work and
fails closed.  Route and store agree on the entity name: the capability id.
"""

from __future__ import annotations

import csv
import importlib
import io
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response

from app import store
from app.models import MODELS
from app.security import require_auth
from app.tenancy import Principal

router = APIRouter()

ROUTE_ENTITIES: Dict[str, str] = {cap: cap for cap in MODELS}


def _action(capability_id: str):
    return importlib.import_module("app.actions." + capability_id.replace("-", "_"))


def _reject(field: str, reason: str, allowed: Optional[List[Any]] = None) -> JSONResponse:
    body = {
        "ok": False,
        "error": "%s: %s" % (field, reason),
        "rejected_field": field,
        "rejection_reason": reason,
    }
    if allowed is not None:
        body["allowed_values"] = list(allowed)
    return JSONResponse(status_code=422, content=body)


def _record_for(capability_id: str, payload: Dict[str, Any]) -> Any:
    """Validate against the declared model; returns a record or JSONResponse."""
    cls = MODELS[capability_id]
    constraints = getattr(cls, "CONSTRAINTS", {}) or {}
    record: Dict[str, Any] = {}
    for name in cls.FIELDS:
        value = payload.get(name)
        rule = constraints.get(name) or {}
        if value in (None, "") and rule.get("required"):
            return _reject(name, "missing_required")
        allowed = rule.get("allowed_values")
        if allowed and value not in (None, "") and value not in allowed:
            return _reject(name, "not_allowed", allowed)
        record[name] = value
    if capability_id == "team_accounts_login" and record.get("mode") == "login":
        email = str(record.get("email") or "").lower()
        for row in store.list_all(cls.ENTITY):
            if str(row.get("email") or "").lower() == email:
                record["salt"] = row.get("salt")
                record["password_hash"] = row.get("password_hash")
                break
    return record


@router.post("/v1/{capability_id}")
def create_record(capability_id: str, payload: Dict[str, Any],
                  principal: Principal = Depends(require_auth)):
    if capability_id not in MODELS:
        return JSONResponse(status_code=404, content={"ok": False, "error": "unknown capability"})
    record = _record_for(capability_id, payload)
    if isinstance(record, JSONResponse):
        return record
    outcome = _action(capability_id).handle(record)
    if outcome.get("ok") is not True:
        return JSONResponse(status_code=200, content={
            "ok": False,
            "capability_id": capability_id,
            "error": str(outcome.get("error") or "capability refused"),
        })
    to_store = outcome.get("record") if isinstance(outcome.get("record"), dict) else record
    entity = MODELS[capability_id].ENTITY
    stored = store.save(entity, to_store, tenant_id=principal.tenant_id)
    body: Dict[str, Any] = {
        "ok": True,
        "capability_id": capability_id,
        "record": stored,
        "id": stored["id"],
    }
    if outcome.get("blocks_unavailable"):
        body["blocks_unavailable"] = outcome["blocks_unavailable"]
    if outcome.get("blocks"):
        body["blocks"] = outcome["blocks"]
    if outcome.get("grounded"):
        body["grounded"] = outcome["grounded"]
    return body


@router.get("/v1/{capability_id}")
def list_records(capability_id: str, request: Request,
                 principal: Principal = Depends(require_auth)):
    if capability_id not in MODELS:
        return JSONResponse(status_code=404, content={"ok": False, "error": "unknown capability"})
    rows = store.list_all(MODELS[capability_id].ENTITY, tenant_id=principal.tenant_id)
    for key, value in request.query_params.items():
        if key in {"limit", "offset"} or not value:
            continue
        rows = [row for row in rows if str(row.get(key)) == str(value)]
    return {"ok": True, "capability_id": capability_id, "items": rows, "total": len(rows)}


@router.get("/v1/defects_site_qa_log/export")
def export_defects(request: Request, principal: Principal = Depends(require_auth)):
    """Export the defect register (filtered) as CSV."""
    rows = store.list_all("defects_site_qa_log", tenant_id=principal.tenant_id)
    for key, value in request.query_params.items():
        if value:
            rows = [row for row in rows if str(row.get(key)) == str(value)]
    buffer = io.StringIO()
    columns = ["id"] + list(MODELS["defects_site_qa_log"].FIELDS)
    writer = csv.DictWriter(buffer, fieldnames=columns, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    return Response(content=buffer.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="defects.csv"'})


@router.get("/v1/project_site_register/{record_id}/open-items")
def project_open_items(record_id: int, principal: Principal = Depends(require_auth)):
    """The dashboard list: this project's items that are not closed."""
    project = store.get("project_site_register", record_id, tenant_id=principal.tenant_id)
    if project is None:
        return JSONResponse(status_code=404, content={"ok": False, "error": "project not found"})
    name = str(project.get("name") or "")
    items = [
        row for row in store.list_all("defects_site_qa_log", tenant_id=principal.tenant_id)
        if str(row.get("status") or "open") != "closed"
        and (not row.get("project") or str(row.get("project")) == name)
    ]
    return {"ok": True, "project": project, "items": items, "total": len(items)}


@router.get("/v1/{capability_id}/{record_id}")
def get_record(capability_id: str, record_id: int,
               principal: Principal = Depends(require_auth)):
    if capability_id not in MODELS:
        return JSONResponse(status_code=404, content={"ok": False, "error": "unknown capability"})
    row = store.get(MODELS[capability_id].ENTITY, record_id, tenant_id=principal.tenant_id)
    if row is None:
        return JSONResponse(status_code=404, content={"ok": False, "error": "record not found"})
    return {"ok": True, "capability_id": capability_id, "record": row, "id": row["id"]}
