"""HTTP surface: one route per capability, over the tenant store.

The route owns persistence (tenant-scoped ``store.save(payload)``); a handler
never writes. A handler that refuses (ok=false) persists nothing and answers
with its reason -- never a stored row over a failed call.
"""

from __future__ import annotations

import importlib
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app import store
from app.models import CAPABILITY_IDS, MODELS
from app.security import rejection_headers
from app.tenancy import principal_from_request

router = APIRouter()

KERNELS = (
    {
        "kernel": "COLLECTOR",
        "title": "Binding surveyor",
        "mandate": "Inventory the Store and bind verified blocks by exact id.",
        "http_routes": ["/v1/catalog"],
        "agent": "collector",
    },
    {
        "kernel": "CLONER",
        "title": "Block stocker",
        "mandate": "Vendor every locked block into the product tree.",
        "http_routes": ["/v1/inventory"],
        "agent": "cloner",
    },
    {
        "kernel": "WRITER",
        "title": "Platform manufacturer",
        "mandate": "Author capabilities, persistence and the UI on the bound kit.",
        "http_routes": ["/v1/capabilities"],
        "agent": "writer",
    },
    {
        "kernel": "TESTER",
        "title": "Acceptance inspector",
        "mandate": "Run the code, product and store gates and report typed failures.",
        "http_routes": ["/v1/gates"],
        "agent": "tester",
    },
    {
        "kernel": "STORE_MANAGER",
        "title": "Store registrar",
        "mandate": "Record provenance and pin what shipped.",
        "http_routes": ["/v1/provenance"],
        "agent": "store_manager",
    },
)


def _capability_or_404(capability_id: str) -> type | None:
    return MODELS.get(capability_id)


def _module_for(capability_id: str):
    return importlib.import_module(f"app.actions.{capability_id}")


def _refusal(field: str, reason: str, allowed: list[Any]) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content={
            "ok": False,
            "error": f"{field}: {reason}",
            "rejected_field": field,
            "rejection_reason": reason,
            "allowed_values": allowed,
        },
        headers=rejection_headers(field, reason, allowed),
    )


@router.get("/v1/jobs")
def jobs(request: Request) -> dict[str, Any]:
    principal_from_request(request)
    return {"ok": True, "jobs": [dict(job) for job in KERNELS]}


@router.get("/v1/catalog")
def catalog(request: Request) -> dict[str, Any]:
    principal_from_request(request)
    return {
        "ok": True,
        "kernel": "COLLECTOR",
        "capabilities": list(CAPABILITY_IDS),
    }


@router.get("/v1/inventory")
def inventory(request: Request) -> dict[str, Any]:
    principal_from_request(request)
    from app.dispatch import load_lock

    return {"ok": True, "kernel": "CLONER", "lock": load_lock()}


@router.get("/v1/gates")
def gates(request: Request) -> dict[str, Any]:
    principal_from_request(request)
    return {
        "ok": True,
        "kernel": "TESTER",
        "runs_over_http": False,
        "gates": ["code", "product", "store"],
    }


@router.get("/v1/provenance")
def provenance(request: Request) -> dict[str, Any]:
    principal_from_request(request)
    return {
        "ok": True,
        "kernel": "STORE_MANAGER",
        "capabilities": [
            {"id": capability_id, "entity": MODELS[capability_id].ENTITY}
            for capability_id in CAPABILITY_IDS
        ],
    }


@router.get("/v1/capabilities")
def capabilities(request: Request) -> dict[str, Any]:
    principal_from_request(request)
    items = []
    for capability_id in CAPABILITY_IDS:
        cls = MODELS[capability_id]
        items.append(
            {
                "id": capability_id,
                "capability_id": capability_id,
                "entity": cls.ENTITY,
                "fields": list(cls.FIELDS),
                "constraints": {k: dict(v) for k, v in cls.CONSTRAINTS.items()},
                "route": f"/v1/{capability_id}",
            }
        )
    return {"ok": True, "items": items}


@router.post("/v1/{capability_id}")
async def create(capability_id: str, request: Request):
    principal = principal_from_request(request)
    cls = _capability_or_404(capability_id)
    if cls is None:
        return JSONResponse(status_code=404, content={"ok": False, "error": "unknown capability"})
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001 - an unparseable body is a client error
        return JSONResponse(
            status_code=422,
            content={"ok": False, "error": "request body must be a JSON object"},
        )
    if not isinstance(body, dict):
        return JSONResponse(
            status_code=422,
            content={"ok": False, "error": "request body must be a JSON object"},
        )
    rejection = cls.validate(body)
    if rejection is not None:
        return _refusal(*rejection)
    module = _module_for(capability_id)
    outcome = module.handle(body)
    if not isinstance(outcome, dict):
        return JSONResponse(
            status_code=500,
            content={"ok": False, "error": "handler returned a non-object"},
        )
    if outcome.get("ok") is False:
        return {
            "ok": False,
            "error": outcome.get("error") or "capability refused",
            "capability": capability_id,
            "block": outcome.get("block"),
        }
    stored = store.save(capability_id, body, principal.tenant_id)
    answer: dict[str, Any] = {
        "ok": True,
        "capability": capability_id,
        "record": stored,
        "stored": stored,
        "id": stored.get("id"),
        "result": outcome.get("result"),
    }
    if outcome.get("blocks_unavailable"):
        answer["blocks_unavailable"] = list(outcome["blocks_unavailable"])
    return answer


@router.get("/v1/{capability_id}")
def list_records(capability_id: str, request: Request):
    principal = principal_from_request(request)
    cls = _capability_or_404(capability_id)
    if cls is None:
        return JSONResponse(status_code=404, content={"ok": False, "error": "unknown capability"})
    rows = store.list_all(capability_id, principal.tenant_id)
    return {"ok": True, "capability": capability_id, "items": rows, "records": rows}


@router.get("/v1/{capability_id}/{record_id}")
def get_record(capability_id: str, record_id: int, request: Request):
    principal = principal_from_request(request)
    cls = _capability_or_404(capability_id)
    if cls is None:
        return JSONResponse(status_code=404, content={"ok": False, "error": "unknown capability"})
    row = store.get(capability_id, record_id, principal.tenant_id)
    if row is None:
        return JSONResponse(status_code=404, content={"ok": False, "error": "record not found"})
    return {"ok": True, "capability": capability_id, "record": row, "id": row.get("id")}
