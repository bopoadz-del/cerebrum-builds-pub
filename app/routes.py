"""HTTP surface for the delivery service platform."""

from __future__ import annotations

import importlib
import math
import re
from datetime import date as _date, time as _time
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from app import dispatch, placeholders, store
from app.models import MODELS
from app.security import require_principal
from app.tenancy import Principal, approved_principals, reset_current, set_current

ROUTE_ENTITIES: Dict[str, str] = {
    capability: str(model.ENTITY or capability)
    for capability, model in MODELS.items()
}

router = APIRouter(prefix="/v1")

KERNEL_JOBS = [
    {
        "kernel": "COLLECTOR",
        "title": "Binding surveyor",
        "mandate": "Survey the brief and bind verified Store blocks by exact id.",
        "http_routes": ["/v1/catalog", "/v1/capabilities"],
        "agent": "collector",
    },
    {
        "kernel": "CLONER",
        "title": "Block stocker",
        "mandate": "Vendor locked blocks at their pinned paths, byte for byte.",
        "http_routes": ["/v1/inventory"],
        "agent": "cloner",
    },
    {
        "kernel": "WRITER",
        "title": "Platform manufacturer",
        "mandate": "Author capability handlers, routes, schema and UI.",
        "http_routes": ["/v1/capabilities"],
        "agent": "writer",
    },
    {
        "kernel": "TESTER",
        "title": "Acceptance inspector",
        "mandate": "Grade the platform against the brief and the store gate.",
        "http_routes": ["/v1/gates"],
        "agent": "tester",
    },
    {
        "kernel": "STORE_MANAGER",
        "title": "Store registrar",
        "mandate": "Register the built platform and its provenance.",
        "http_routes": ["/v1/provenance"],
        "agent": "store_manager",
    },
]


def _capability_item(capability: str, model: Any) -> Dict[str, Any]:
    return {
        "id": capability,
        "capability_id": capability,
        "name": capability.replace("_", " ").title(),
        "entity": ROUTE_ENTITIES.get(capability, capability),
        "fields": list(getattr(model, "FIELDS", []) or []),
        "constraints": dict(getattr(model, "CONSTRAINTS", {}) or {}),
        "path": "/v1/" + capability,
    }


_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _finite(value: Any) -> bool:
    """JSON can carry NaN/Infinity; a stored one poisons every later response."""
    if isinstance(value, bool) or value is None:
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, Decimal):
        return value.is_finite()
    if isinstance(value, (list, tuple)):
        return all(_finite(item) for item in value)
    if isinstance(value, dict):
        return all(_finite(item) and _finite(key) for key, item in value.items())
    return True


def _type_problem(rule: Dict[str, Any], value: Any) -> Optional[str]:
    kind = str(rule.get("type") or "")
    if kind == "int":
        if isinstance(value, bool):
            return "invalid_type"
        try:
            number = int(str(value))
        except (TypeError, ValueError):
            return "invalid_type"
        if "min" in rule and number < int(rule["min"]):
            return "out_of_range"
        if "max" in rule and number > int(rule["max"]):
            return "out_of_range"
    elif kind == "date":
        try:
            _date.fromisoformat(str(value))
        except (TypeError, ValueError):
            return "invalid_format"
    elif kind == "time":
        try:
            _time.fromisoformat(str(value))
        except (TypeError, ValueError):
            return "invalid_format"
    if rule.get("format") == "email" and not _EMAIL.match(str(value)):
        return "invalid_format"
    return None


def _validate(capability: str, payload: Dict[str, Any]) -> Optional[JSONResponse]:
    model = MODELS.get(capability)
    if model is None:
        return None
    if not _finite(payload):
        return _rejection(capability, "payload", "invalid_number", None)
    constraints = getattr(model, "CONSTRAINTS", {}) or {}
    for name, rule in constraints.items():
        value = payload.get(name)
        if rule.get("required") and value in (None, ""):
            return _rejection(capability, name, "missing_required", rule.get("allowed_values"))
        allowed = rule.get("allowed_values")
        if allowed and value not in (None, "") and value not in allowed:
            return _rejection(capability, name, "not_allowed", list(allowed))
        if value not in (None, ""):
            problem = _type_problem(rule, value)
            if problem:
                return _rejection(capability, name, problem, None)
        if rule.get("approval") and value not in (None, ""):
            if str(value) not in set(approved_principals()):
                return _rejection(capability, name, "not_allowed", sorted(approved_principals()))
    return None


def _envelope(result: Any, capability: str, *, source: str, layer: Optional[str] = None, formula: Any = None, block_ids: Optional[List[str]] = None) -> Dict[str, Any]:
    """The one exit: every answer this router serves goes through dispatch."""
    return dispatch.result_envelope(
        result,
        capability_id=capability,
        source=source,
        layer=layer,
        formula=formula,
        block_ids=block_ids,
    )


def _rejection(capability: str, field: str, reason: str, allowed: Optional[List[Any]]) -> JSONResponse:
    body: Dict[str, Any] = {
        "ok": False,
        "error": "field rejected: %s (%s)" % (field, reason),
        "rejected_field": field,
        "rejection_reason": reason,
    }
    if allowed is not None:
        body["allowed_values"] = list(allowed)
    body = _envelope(body, capability, source="app.routes._validate")
    headers = {
        "X-Rejected-Field": __import__("json").dumps(field),
        "X-Rejection-Reason": reason,
    }
    if allowed is not None:
        headers["X-Allowed-Values"] = __import__("json").dumps(list(allowed))
    return JSONResponse(status_code=422, content=body, headers=headers)


def _handler(capability: str):
    module = importlib.import_module("app.actions." + str(capability))
    return module


@router.get("/jobs")
def jobs(principal: Principal = Depends(require_principal)) -> Dict[str, Any]:
    return _envelope(
        {"ok": True, "kernel": "COLLECTOR", "jobs": KERNEL_JOBS},
        "platform_jds",
        source="app.routes.jobs",
        layer="kernel",
    )


@router.get("/catalog")
def catalog(principal: Principal = Depends(require_principal)) -> Dict[str, Any]:
    return _envelope(
        {
            "ok": True,
            "kernel": "COLLECTOR",
            "capabilities": [_capability_item(cap, model) for cap, model in MODELS.items()],
        },
        "platform_catalog",
        source="app.routes.catalog",
        layer="kernel",
    )


@router.get("/inventory")
def inventory(principal: Principal = Depends(require_principal)) -> Dict[str, Any]:
    from app.dispatch import LOCKED_PATHS

    return _envelope(
        {
            "ok": True,
            "kernel": "CLONER",
            "lock": dict(LOCKED_PATHS),
            "blocks": sorted(LOCKED_PATHS),
        },
        "platform_inventory",
        source="app.routes.inventory",
        layer="kernel",
    )


@router.get("/capabilities")
def capabilities(principal: Principal = Depends(require_principal)) -> Dict[str, Any]:
    return _envelope(
        {
            "ok": True,
            "kernel": "COLLECTOR",
            "items": [_capability_item(cap, model) for cap, model in MODELS.items()],
            "total": len(MODELS),
        },
        "platform_capabilities",
        source="app.routes.capabilities",
        layer="kernel",
    )


@router.get("/gates")
def gates(principal: Principal = Depends(require_principal)) -> Dict[str, Any]:
    return _envelope(
        {
            "ok": True,
            "kernel": "TESTER",
            "runs_over_http": False,
            "gates": ["workspace_compiles", "writer_behaviour", "round_trip", "ui_end_to_end"],
        },
        "platform_gates",
        source="app.routes.gates",
        layer="kernel",
    )


@router.get("/provenance")
def provenance(principal: Principal = Depends(require_principal)) -> Dict[str, Any]:
    return _envelope(
        {
            "ok": True,
            "kernel": "STORE_MANAGER",
            "capabilities": sorted(MODELS),
            "blocks": sorted(__import__("app.dispatch", fromlist=["LOCKED_PATHS"]).LOCKED_PATHS),
        },
        "platform_provenance",
        source="app.routes.provenance",
        layer="kernel",
    )


from app.routers import rag as rag_router  # noqa: E402

router.include_router(rag_router.router)


@router.post("/{capability}")
def create_record(
    capability: str,
    payload: Dict[str, Any] = Body(default={}),
    principal: Principal = Depends(require_principal),
) -> Any:
    if capability not in MODELS:
        return JSONResponse(
            status_code=404,
            content=_envelope({"ok": False, "error": "unknown capability"}, capability, source="app.routes.create_record"),
        )
    if placeholders.is_placeholder(capability):
        body = placeholders.refusal(capability)
        return JSONResponse(
            status_code=503,
            content=_envelope(body, capability, source="app.placeholders.refusal"),
        )
    if not isinstance(payload, dict):
        return JSONResponse(
            status_code=422,
            content=_envelope(
                {"ok": False, "error": "body must be an object"},
                capability,
                source="app.routes.create_record",
            ),
        )
    rejected = _validate(capability, payload)
    if rejected is not None:
        return rejected
    module = _handler(capability)
    handle = getattr(module, "handle", None)
    if not callable(handle):
        return JSONResponse(
            status_code=500,
            content=_envelope({"ok": False, "error": "handler missing"}, capability, source="app.routes.create_record"),
        )
    block_ids = list(getattr(module, "BLOCK_IDS", []) or [])
    tokens = set_current(principal)
    try:
        # The handler runs through dispatch, so every result -- success or
        # refusal -- leaves through the same envelope builder.
        result = dispatch.dispatch_action(
            capability,
            handle,
            payload,
            block_ids=block_ids,
        )
    finally:
        reset_current(tokens)
    if result.get("ok") is False:
        result["id"] = None
        return JSONResponse(status_code=200, content=result)
    # Reserved envelope keys are never accepted from the caller: provenance
    # is produced by dispatch, not by the record being posted.
    record = {
        key: value
        for key, value in payload.items()
        if key not in ("id", "tenant_id", "formula", "authority", "envelope")
    }
    handler_record = result.get("record")
    if isinstance(handler_record, dict):
        for key, value in handler_record.items():
            if value is not None:
                record[key] = value
    record["tenant_id"] = principal.tenant_id
    record["formula"] = result.get("formula")
    record["authority"] = result.get("authority")
    stored = store.save(ROUTE_ENTITIES[capability], record, tenant_id=principal.tenant_id)
    body: Dict[str, Any] = dict(result)
    body["ok"] = True
    body["record"] = stored
    body["stored"] = stored
    body["id"] = stored["id"]
    return body


@router.get("/{capability}")
def list_records(
    capability: str,
    principal: Principal = Depends(require_principal),
) -> Any:
    if capability not in MODELS:
        return JSONResponse(
            status_code=404,
            content=_envelope({"ok": False, "error": "unknown capability"}, capability, source="app.routes.list_records"),
        )
    rows = store.list_all(ROUTE_ENTITIES[capability], tenant_id=principal.tenant_id)
    body = _envelope(
        {"ok": True, "items": rows, "total": len(rows)},
        capability,
        source="app.store.list_all",
    )
    return body


@router.get("/{capability}/{record_id}")
def get_record(
    capability: str,
    record_id: str,
    principal: Principal = Depends(require_principal),
) -> Any:
    if capability not in MODELS:
        return JSONResponse(
            status_code=404,
            content=_envelope({"ok": False, "error": "unknown capability"}, capability, source="app.routes.get_record"),
        )
    row = store.get(ROUTE_ENTITIES[capability], record_id, tenant_id=principal.tenant_id)
    if row is None:
        return JSONResponse(
            status_code=404,
            content=_envelope({"ok": False, "error": "record not found"}, capability, source="app.routes.get_record"),
        )
    payload: Dict[str, Any] = {
        "ok": True,
        "record": row,
        "stored": row,
        "id": row.get("id"),
        "formula": row.get("formula"),
    }
    if isinstance(row.get("authority"), dict):
        # The authority that produced the stored answer travels with it.
        payload["authority"] = row["authority"]
    return _envelope(
        payload,
        capability,
        source="app.store.get",
        layer=(row.get("authority") or {}).get("layer") if isinstance(row.get("authority"), dict) else None,
        formula=row.get("formula"),
    )


# Explicit per-capability routes so the served OpenAPI document names every
# capability path the console drives (the dynamic routes remain for the
# harness's generic probes).
def _register_declared_routes() -> None:
    for capability in MODELS:
        def _create(payload: Dict[str, Any] = Body(default={}), principal: Principal = Depends(require_principal), _cap: str = capability) -> Any:
            return create_record(_cap, payload, principal)

        def _list(principal: Principal = Depends(require_principal), _cap: str = capability) -> Any:
            return list_records(_cap, principal)

        def _get(record_id: str, principal: Principal = Depends(require_principal), _cap: str = capability) -> Any:
            return get_record(_cap, record_id, principal)

        _create.__name__ = "create_" + capability
        _list.__name__ = "list_" + capability
        _get.__name__ = "get_" + capability
        router.add_api_route("/" + capability, _create, methods=["POST"], name=_create.__name__)
        router.add_api_route("/" + capability, _list, methods=["GET"], name=_list.__name__)
        router.add_api_route("/" + capability + "/{record_id}", _get, methods=["GET"], name=_get.__name__)


_register_declared_routes()
