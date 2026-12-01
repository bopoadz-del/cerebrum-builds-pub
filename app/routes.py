"""HTTP surface: one POST and two GETs per declared capability.

The route is the only writer. It authenticates the tenant, validates the
payload against the capability's own model, calls the handler, and — when the
handler did not refuse — saves the request under that tenant. A failed handler
persists nothing.
"""

from __future__ import annotations

import importlib
import json
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from app import jobs, store
from app.models import MODELS
from app.tenancy import Tenant, Unauthorized, resolve_tenant

router = APIRouter()

ROUTE_ENTITIES: Dict[str, str] = {
    capability_id: cls.ENTITY for capability_id, cls in MODELS.items()
}


def _auth(request: Request) -> Tenant:
    try:
        return resolve_tenant(request.headers)
    except Unauthorized as exc:
        raise HTTPException(status_code=401, detail=str(exc))


class _HttpError(Exception):
    def __init__(self, status_code: int, body: Dict[str, Any],
                 headers: Optional[Dict[str, str]] = None):
        self.status_code = status_code
        self.body = body
        self.headers = headers or {}
        super().__init__(body.get("error") or status_code)


def _rejected(field: str, reason: str, allowed: Optional[List[Any]] = None) -> _HttpError:
    from fastapi.encoders import jsonable_encoder

    body = {
        "ok": False,
        "error": f"{field}: {reason}",
        "rejected_field": field,
        "rejection_reason": reason,
    }
    headers = {
        "X-Rejected-Field": json.dumps(field),
        "X-Rejection-Reason": reason,
    }
    if allowed is not None:
        body["allowed_values"] = list(allowed)
        headers["X-Allowed-Values"] = json.dumps(jsonable_encoder(list(allowed)))
    return _HttpError(422, body, headers)


def _validate(capability_id: str, payload: Dict[str, Any]) -> None:
    cls = MODELS[capability_id]
    constraints = getattr(cls, "CONSTRAINTS", {}) or {}
    for name in getattr(cls, "FIELDS", []) or []:
        rules = constraints.get(name) or {}
        value = payload.get(name)
        if rules.get("required") and (value is None or value == ""):
            raise _rejected(name, "missing_required")
        allowed = rules.get("allowed_values")
        if value is not None and allowed and value not in allowed:
            raise _rejected(name, "not_allowed", allowed)


def _handler(capability_id: str):
    module = importlib.import_module(
        "app.actions." + capability_id.replace("-", "_")
    )
    return module.handle


def _error_response(exc: _HttpError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content=exc.body,
                        headers=exc.headers)


def _make_post(capability_id: str):
    def post(request: Request, payload: Optional[Dict[str, Any]] = None):
        tenant = _auth(request)
        body = dict(payload or {})
        try:
            _validate(capability_id, body)
        except _HttpError as exc:
            return _error_response(exc)
        try:
            handle = _handler(capability_id)
            result = handle(body)
        except Exception as exc:  # noqa: BLE001 -- a refusal is data, not a 500
            return JSONResponse(
                status_code=200,
                content={"ok": False, "error": f"{type(exc).__name__}: {exc}"},
            )
        if not isinstance(result, dict):
            result = {"ok": True, "result": result}
        if result.get("ok") is False:
            return JSONResponse(
                status_code=200,
                content={
                    "ok": False,
                    "error": str(result.get("error") or "refused"),
                    "result": result,
                },
            )
        record = store.save(
            ROUTE_ENTITIES[capability_id], body, tenant.tenant_id
        )
        return {
            "ok": True,
            "stored": record,
            "result": result,
            "capability": capability_id,
            "entity": ROUTE_ENTITIES[capability_id],
        }

    post.__name__ = "post_" + capability_id.replace("-", "_")
    return post


def _make_list(capability_id: str):
    def list_records(request: Request):
        tenant = _auth(request)
        items = store.list_all(ROUTE_ENTITIES[capability_id], tenant.tenant_id)
        return {"ok": True, "items": items, "total": len(items),
                "capability": capability_id}

    list_records.__name__ = "list_" + capability_id.replace("-", "_")
    return list_records


def _make_get(capability_id: str):
    def get_record(request: Request, item_id: int):
        tenant = _auth(request)
        record = store.get(
            ROUTE_ENTITIES[capability_id], item_id, tenant.tenant_id
        )
        if record is None:
            return JSONResponse(
                status_code=404,
                content={"ok": False, "error": "not found",
                         "capability": capability_id, "id": item_id},
            )
        return {"ok": True, "item": record, "capability": capability_id}

    get_record.__name__ = "get_" + capability_id.replace("-", "_")
    return get_record


# -- static routes (registered before the dynamic capability routes) --------

@router.get("/v1/jobs")
def list_jobs(request: Request):
    _auth(request)
    return {"ok": True, "jobs": jobs.KERNELS, "kernel": "WRITER"}


@router.get("/v1/catalog")
def catalog(request: Request):
    _auth(request)
    return {"ok": True, "kernel": "COLLECTOR", "blocks": [
        "audit", "auth", "code", "education_v2", "image", "ocr", "pdf",
        "program_engine", "skills", "storage", "validation", "version", "web",
    ]}


@router.get("/v1/inventory")
def inventory(request: Request):
    _auth(request)
    lock: Dict[str, Any] = {}
    try:
        from pathlib import Path

        lock = json.loads(
            (Path(__file__).resolve().parents[1] / "blocks.lock.json")
            .read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        lock = {"blocks": {}}
    return {"ok": True, "kernel": "CLONER", "lock": lock, "blocks": lock.get("blocks", {})}


@router.get("/v1/capabilities")
def capabilities(request: Request):
    _auth(request)
    items = []
    for capability_id, cls in MODELS.items():
        items.append(
            {
                "id": capability_id,
                "capability_id": capability_id,
                "entity": cls.ENTITY,
                "fields": list(cls.FIELDS),
                "constraints": dict(cls.CONSTRAINTS),
                "route": f"/v1/{capability_id}",
            }
        )
    return {"ok": True, "items": items, "total": len(items), "kernel": "WRITER"}


@router.get("/v1/gates")
def gates(request: Request):
    _auth(request)
    return {"ok": True, "kernel": "TESTER", "runs_over_http": False,
            "gates": ["code", "writer_behaviour", "product", "store"]}


@router.get("/v1/provenance")
def provenance(request: Request):
    _auth(request)
    return {"ok": True, "kernel": "STORE_MANAGER", "blocks": [
        {"id": "program_engine", "version": "1.0.0", "kit": "platform",
         "trust_tier": "platform"},
    ]}


# -- capability routes ------------------------------------------------------

for _capability_id in MODELS:
    router.add_api_route(
        "/v1/" + _capability_id,
        _make_post(_capability_id),
        methods=["POST"],
        status_code=200,
    )
    router.add_api_route(
        "/v1/" + _capability_id,
        _make_list(_capability_id),
        methods=["GET"],
        status_code=200,
    )
    router.add_api_route(
        "/v1/" + _capability_id + "/{item_id}",
        _make_get(_capability_id),
        methods=["GET"],
        status_code=200,
    )
