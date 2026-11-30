"""HTTP surface over the capability handlers: /v1/{capability}."""

from __future__ import annotations

import importlib
from typing import Any, Dict, List

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import JSONResponse

from app import store, tenancy
from app.domain_ops import input_schema_for
from app.models import MODELS, SPECS
from app.security import principal_from

router = APIRouter()
ROUTE_ENTITIES: Dict[str, str] = {}


def _entity(capability: str) -> str:
    return getattr(MODELS[capability], "ENTITY", capability) or capability


def _validate(capability: str, payload: Any):
    if not isinstance(payload, dict):
        raise HTTPException(status_code=422, detail="request body must be a JSON object")
    model = MODELS[capability]
    if "id" in payload or "action" in payload:
        raise HTTPException(status_code=422, detail="id and action are reserved keys")
    for name in model.FIELDS:
        rule = model.CONSTRAINTS.get(name, {})
        value = payload.get(name)
        if rule.get("required") and (value is None or value == ""):
            raise HTTPException(status_code=422, detail=[{
                "loc": ["body", name], "msg": "field required", "type": "value_error.missing",
            }])
        allowed = rule.get("allowed_values")
        if value not in (None, "") and allowed and value not in allowed:
            raise HTTPException(status_code=422, detail=[{
                "loc": ["body", name], "msg": f"value must be one of: {', '.join(map(str, allowed))}",
                "type": "value_error.const", "ctx": {"allowed": allowed},
            }])
    return payload


def _handler(capability: str):
    module = importlib.import_module("app.actions." + capability.replace("-", "_"))
    return module.handle


def _error_body(capability: str, payload: Any) -> Dict[str, Any]:
    name = payload.get("capability") or capability
    return {"ok": False, "capability": name, "error": str(payload.get("error") or "refused")}


def _filters(capability: str, request: Request, rows: List[dict]) -> List[dict]:
    query = request.query_params
    for name in ("machine_type", "size_class", "machine_status", "status", "direction"):
        value = query.get(name)
        if value:
            rows = [row for row in rows if str(row.get(name) or "") == value]
    needle = query.get("q")
    if needle:
        low = needle.lower()
        rows = [row for row in rows if any(low in str(v).lower() for v in row.values() if v is not None)]
    return rows


def _register(capability: str) -> None:
    entity = _entity(capability)
    ROUTE_ENTITIES[capability] = entity

    def post(request: Request, payload: dict = Body(...)):
        principal = principal_from(request)
        token = tenancy.set_current_tenant(principal.tenant_id)
        try:
            return _run_with_tenant(capability, payload, principal.tenant_id)
        finally:
            tenancy.reset_current_tenant(token)

    def get_list(request: Request):
        principal = principal_from(request)
        rows = store.list_all(entity, tenant_id=principal.tenant_id)
        rows = _filters(capability, request, rows)
        return {"ok": True, "capability": capability, "items": rows, "total": len(rows),
                "entity": entity}

    def get_one(record_id: str, request: Request):
        principal = principal_from(request)
        row = store.get(entity, record_id, tenant_id=principal.tenant_id)
        if row is None:
            raise HTTPException(status_code=404, detail="record not found")
        return {"ok": True, "capability": capability, "record": row, "id": row.get("id")}

    post.__name__ = f"post_{capability}"
    get_list.__name__ = f"list_{capability}"
    get_one.__name__ = f"get_{capability}"
    router.add_api_route(f"/v1/{capability}", post, methods=["POST"], name=post.__name__)
    router.add_api_route(f"/v1/{capability}", get_list, methods=["GET"], name=get_list.__name__)
    router.add_api_route(f"/v1/{capability}/{{record_id}}", get_one, methods=["GET"], name=get_one.__name__)


def _run_with_tenant(capability: str, payload: Dict[str, Any], tenant_id: str) -> JSONResponse:
    try:
        body = _validate(capability, payload)
    except HTTPException as exc:
        detail = exc.detail
        field = None
        if isinstance(detail, list) and detail:
            field = (detail[0].get("loc") or [None, None])[-1]
        return JSONResponse(status_code=422, content={
            "ok": False, "capability": capability, "error": str(detail),
            "rejected_field": field, "rejection_reason": "missing_required",
        })
    handler = _handler(capability)
    try:
        result = handler(dict(body))
    except ValueError as exc:
        return JSONResponse(status_code=422, content={
            "ok": False, "capability": capability, "error": str(exc),
            "rejected_field": None, "rejection_reason": "invalid",
        })
    if not isinstance(result, dict):
        return JSONResponse(status_code=500, content={"ok": False, "capability": capability,
                                                     "error": "handler returned no mapping"})
    if result.get("ok") is False:
        status = 422 if result.get("rejected_field") else 200
        return JSONResponse(status_code=status, content=result)
    saved = store.save(_entity(capability), body, tenant_id=tenant_id)
    response = {"ok": True, "capability": capability, "id": saved.get("id"),
                "record": saved, "stored": saved}
    for key in ("blocks_unavailable", "settings", "result", "authority"):
        if key in result:
            response[key] = result[key]
    return JSONResponse(status_code=200, content=response)


for _capability in MODELS:
    _register(_capability)
