"""HTTP surface over the capability actions.

POST /v1/{capability} validates the request against the capability's own
declared FIELDS/CONSTRAINTS, runs the handler, and only then persists the
request for the authenticated tenant. GET /v1/{capability} lists that
tenant's records; GET /v1/{capability}/{id} returns one or 404.
"""

from __future__ import annotations

import importlib
import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import JSONResponse

from app import store
from app.models import MODELS
from app.security import AuthenticationError
from app.tenancy import resolve_tenant

ROUTE_ENTITIES: Dict[str, str] = {cap: cls.ENTITY for cap, cls in MODELS.items()}

logger = logging.getLogger("platform.capabilities")

router = APIRouter()

ROOT = Path(__file__).resolve().parents[1]

JOBS: List[Dict[str, Any]] = [
    {
        "kernel": "COLLECTOR",
        "title": "Binding surveyor",
        "mandate": "Survey the block store and bind verified ids.",
        "http_routes": ["/v1/catalog"],
        "agent": "COLLECTOR",
    },
    {
        "kernel": "CLONER",
        "title": "Block stocker",
        "mandate": "Validate and vendor locked blocks.",
        "http_routes": ["/v1/inventory"],
        "agent": "CLONER",
    },
    {
        "kernel": "WRITER",
        "title": "Platform manufacturer",
        "mandate": "Author handlers, routes and the persisted entity schema.",
        "http_routes": ["/v1/capabilities"],
        "agent": "WRITER",
    },
    {
        "kernel": "TESTER",
        "title": "Acceptance inspector",
        "mandate": "Run the gates against the booted product.",
        "http_routes": ["/v1/gates"],
        "agent": "TESTER",
    },
    {
        "kernel": "STORE_MANAGER",
        "title": "Store registrar",
        "mandate": "Register the product and its provenance.",
        "http_routes": ["/v1/provenance"],
        "agent": "STORE_MANAGER",
    },
]


def _principal(request: Request):
    try:
        return resolve_tenant(request.headers.get("authorization"))
    except AuthenticationError:
        raise HTTPException(
            status_code=401,
            detail="authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )


def _rejection(field: Optional[str], reason: str, allowed: Optional[list] = None) -> JSONResponse:
    body: Dict[str, Any] = {
        "ok": False,
        "error": reason,
        "rejected_field": field,
        "rejection_reason": reason,
    }
    headers: Dict[str, str] = {}
    if field is not None:
        headers["X-Rejected-Field"] = json.dumps(field)
        headers["X-Rejection-Reason"] = reason
    if allowed is not None:
        body["allowed_values"] = list(allowed)
        headers["X-Allowed-Values"] = json.dumps(list(allowed))
    return JSONResponse(status_code=422, content=body, headers=headers)


def validate_payload(capability_id: str, payload: Any) -> Optional[JSONResponse]:
    if not isinstance(payload, dict):
        return _rejection(None, "body_must_be_object")
    if "action" in payload:
        return _rejection("action", "reserved_keyword")
    cls = MODELS[capability_id]
    for name in cls.FIELDS:
        rules = cls.CONSTRAINTS.get(name) or {}
        value = payload.get(name)
        if rules.get("required") and (value is None or value == ""):
            return _rejection(name, "missing_required")
        if value is None:
            continue
        allowed = rules.get("allowed_values")
        if allowed and value not in allowed:
            return _rejection(name, "not_allowed", allowed)
    return None


def _field_spec(capability_id: str) -> List[Dict[str, Any]]:
    cls = MODELS[capability_id]
    out = []
    for name in cls.FIELDS:
        rules = cls.CONSTRAINTS.get(name) or {}
        out.append(
            {
                "name": name,
                "type": "string",
                "required": bool(rules.get("required")),
                "allowed_values": rules.get("allowed_values"),
                "format": rules.get("format"),
            }
        )
    return out


@router.get("/v1/jobs")
def jobs(request: Request) -> Dict[str, Any]:
    _principal(request)
    return {"kernel": "WRITER", "jobs": JOBS}


@router.get("/v1/catalog")
def catalog(request: Request) -> Dict[str, Any]:
    _principal(request)
    return {"kernel": "COLLECTOR", "capabilities": list(MODELS), "blocks": list(MODELS)}


@router.get("/v1/inventory")
def inventory(request: Request) -> Dict[str, Any]:
    _principal(request)
    try:
        lock = json.loads((ROOT / "blocks.lock.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        lock = {"blocks": {}, "kits": {}}
    return {"kernel": "CLONER", "lock": lock, "capabilities": list(MODELS)}


@router.get("/v1/capabilities")
def capabilities(request: Request) -> Dict[str, Any]:
    _principal(request)
    items = [
        {
            "id": capability_id,
            "capability_id": capability_id,
            "entity": cls.ENTITY,
            "fields": _field_spec(capability_id),
        }
        for capability_id, cls in MODELS.items()
    ]
    return {"items": items, "capabilities": [item["id"] for item in items]}


@router.get("/v1/gates")
def gates(request: Request) -> Dict[str, Any]:
    _principal(request)
    return {
        "kernel": "TESTER",
        "runs_over_http": False,
        "gates": ["writer_behaviour", "round_trip", "store_gate", "ui_end_to_end"],
    }


@router.get("/v1/provenance")
def provenance(request: Request) -> Dict[str, Any]:
    _principal(request)
    try:
        record = json.loads(
            (ROOT / "docs" / "provenance" / "provenance.json").read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        record = {}
    return {"kernel": "STORE_MANAGER", "provenance": record}


def _handler_module(capability_id: str):
    return importlib.import_module("app.actions." + capability_id.replace("-", "_"))


def _declared_filters(cls, query: Any) -> Dict[str, str]:
    """Filter a listing by any field the capability declares, never by a
    per-capability rule. Unknown query keys are ignored."""
    wanted: Dict[str, str] = {}
    for name in cls.FIELDS:
        value = query.get(name) if hasattr(query, "get") else None
        if value not in (None, ""):
            wanted[name] = str(value)
    return wanted


@router.post("/v1/{capability_id}")
def create_record(capability_id: str, request: Request, payload: dict = Body(...)):
    principal = _principal(request)
    cls = MODELS.get(capability_id)
    if cls is None:
        raise HTTPException(status_code=404, detail=f"unknown capability: {capability_id}")
    rejection = validate_payload(capability_id, payload)
    if rejection is not None:
        return rejection
    try:
        handler = _handler_module(capability_id)
        result = handler.handle(dict(payload))
    except Exception:  # fail loud, never persist on a crashed handler
        logger.exception("capability %s failed", capability_id)
        return JSONResponse(
            status_code=503,
            content={
                "ok": False,
                "error": "capability execution failed",
                "error_kind": "handler_failed",
            },
        )
    if not isinstance(result, dict):
        return JSONResponse(
            status_code=502,
            content={"ok": False, "error": "handler returned a non-mapping"},
        )
    if result.get("ok") is False:
        refusal: Dict[str, Any] = {
            "ok": False,
            "error": str(result.get("error") or "capability refused"),
            "error_kind": str(result.get("error_kind") or "block_failed"),
        }
        # A named refusal keeps its detail: which field was rejected and the
        # checks that failed, so the caller can see the cause, not just a code.
        for name in ("rejected_field", "rejection_reason", "violations"):
            if result.get(name) is not None:
                refusal[name] = result[name]
        return JSONResponse(status_code=502, content=refusal)
    sensitive = set(getattr(cls, "SENSITIVE_FIELDS", ()) or ())
    record = {
        name: payload.get(name)
        for name in cls.FIELDS
        if name in payload and name not in sensitive
    }
    saved = store.save(cls.ENTITY, record, principal.tenant_id)
    return {
        "ok": True,
        "record": saved,
        "stored": saved,
        "id": saved["id"],
        "result": result.get("result"),
    }


@router.get("/v1/{capability_id}")
def list_records(capability_id: str, request: Request):
    principal = _principal(request)
    cls = MODELS.get(capability_id)
    if cls is None:
        raise HTTPException(status_code=404, detail=f"unknown capability: {capability_id}")
    all_items = store.list_all(cls.ENTITY, principal.tenant_id)
    wanted = _declared_filters(cls, request.query_params)
    items = all_items
    if wanted:
        items = [row for row in items if all(str(row.get(k)) == v for k, v in wanted.items())]
    body: Dict[str, Any] = {"ok": True, "items": items, "total": len(items)}
    # A capability may add a read view over its own listing (for example the
    # effective value resolved across config scopes). The hook sees the whole
    # tenant listing so scope resolution is not narrowed by a filter, and its
    # failure never hides the stored records.
    try:
        module = _handler_module(capability_id)
    except Exception:
        module = None
    view = getattr(module, "list_view", None) if module is not None else None
    if callable(view):
        try:
            extra = view(all_items, wanted)
        except Exception:
            logger.exception("capability %s list view failed", capability_id)
            extra = None
        if isinstance(extra, dict):
            body.update(extra)
    return body


@router.get("/v1/{capability_id}/{record_id}")
def get_record(capability_id: str, record_id: int, request: Request):
    principal = _principal(request)
    cls = MODELS.get(capability_id)
    if cls is None:
        raise HTTPException(status_code=404, detail=f"unknown capability: {capability_id}")
    row = store.get(cls.ENTITY, record_id, principal.tenant_id)
    if row is None:
        raise HTTPException(status_code=404, detail="record not found")
    return {"ok": True, "record": row, "id": row["id"]}
