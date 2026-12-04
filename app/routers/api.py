"""HTTP surface: one create, one list and one read per capability.

Every /v1 route authenticates its caller and resolves the tenant from the
bearer token. Persistence is the route's job (a handler has no tenant): the
request record is saved to the capability's own entity and the answer carries
the stored record and its id.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import JSONResponse

from app import authority, formulas, security, stock, store
from app.actions import (
    add_stock_item,
    audit,
    local_stock_store,
    low_stock_list,
    update_item_quantity,
)
from app.models import MODELS

ROUTE_ENTITIES: Dict[str, str] = {cap: cls.ENTITY for cap, cls in MODELS.items()}

HANDLERS = {
    "add_stock_item": add_stock_item,
    "update_item_quantity": update_item_quantity,
    "low_stock_list": low_stock_list,
    "local_stock_store": local_stock_store,
    "audit": audit,
}

DISPLAY_NAMES = {
    "add_stock_item": "Add stock item",
    "update_item_quantity": "Update item quantity",
    "low_stock_list": "Low stock list",
    "local_stock_store": "Local stock store",
    "audit": "Audit",
}

router = APIRouter(prefix="/v1")


def _tenant(request: Request) -> str:
    return security.authenticate(request).tenant_id


def _public_field(name: str, rules: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {"name": name, "type": str(rules.get("type") or "str")}
    for key in ("required", "min", "max", "allowed_values", "format"):
        if key in rules:
            out[key] = rules[key]
    return out


def _fields(cls) -> List[Dict[str, Any]]:
    constraints = getattr(cls, "CONSTRAINTS", {}) or {}
    return [
        _public_field(name, {**(constraints.get(name) or {}), "type": (constraints.get(name) or {}).get("type", "str")})
        for name in getattr(cls, "FIELDS", [])
    ]


@router.get("/capabilities")
def list_capabilities(request: Request) -> Dict[str, Any]:
    _tenant(request)
    items = []
    for cap, cls in MODELS.items():
        fields = _fields(cls)
        items.append(
            {
                "id": cap,
                "capability_id": cap,
                "name": DISPLAY_NAMES.get(cap, cap),
                "description": (cls.__doc__ or "").strip(),
                "entity": cls.ENTITY,
                "fields": fields,
                "input_schema": {
                    "type": "object",
                    "properties": {
                        field["name"]: {
                            "type": {"int": "integer", "float": "number", "bool": "boolean"}.get(
                                field["type"], "string"
                            ),
                            **({"enum": field["allowed_values"]} if field.get("allowed_values") else {}),
                            **({"minimum": field["min"]} if "min" in field else {}),
                        }
                        for field in fields
                    },
                    "required": [f["name"] for f in fields if f.get("required")],
                },
            }
        )
    return {"ok": True, "items": items, "total": len(items)}


@router.get("/jobs")
def list_jobs(request: Request) -> Dict[str, Any]:
    _tenant(request)
    jobs = [
        {
            "kernel": "COLLECTOR",
            "title": "Binding surveyor",
            "mandate": "Inventory the Store and bind verified blocks by exact id.",
            "http_routes": ["/v1/catalog", "/v1/capabilities"],
            "agent": "collector",
        },
        {
            "kernel": "CLONER",
            "title": "Block stocker",
            "mandate": "Vendor locked blocks into the product tree.",
            "http_routes": ["/v1/inventory"],
            "agent": "cloner",
        },
        {
            "kernel": "WRITER",
            "title": "Platform manufacturer",
            "mandate": "Author handlers, routes and the operator console.",
            "http_routes": ["/v1/capabilities"],
            "agent": "writer",
        },
        {
            "kernel": "TESTER",
            "title": "Acceptance inspector",
            "mandate": "Run the product's gates against the booted platform.",
            "http_routes": ["/v1/gates"],
            "agent": "tester",
        },
        {
            "kernel": "STORE_MANAGER",
            "title": "Store registrar",
            "mandate": "Record provenance and package the store build.",
            "http_routes": ["/v1/provenance"],
            "agent": "store_manager",
        },
    ]
    return {"ok": True, "jobs": jobs}


@router.get("/catalog")
def catalog(request: Request) -> Dict[str, Any]:
    _tenant(request)
    return {
        "ok": True,
        "kernel": "COLLECTOR",
        "capabilities": list(MODELS),
        "blocks": ["audit", "local_drive"],
    }


@router.get("/inventory")
def inventory(request: Request) -> Dict[str, Any]:
    _tenant(request)
    return {
        "ok": True,
        "kernel": "CLONER",
        "capabilities": list(MODELS),
        "blocks": ["audit", "local_drive"],
        "lock": "blocks.lock.json",
    }


@router.get("/gates")
def gates(request: Request) -> Dict[str, Any]:
    _tenant(request)
    return {
        "ok": True,
        "kernel": "TESTER",
        "runs_over_http": False,
        "gates": ["boot", "gates", "round_trip", "writer_behaviour", "store_acceptance"],
        "capabilities": list(MODELS),
    }


@router.get("/provenance")
def provenance(request: Request) -> Dict[str, Any]:
    _tenant(request)
    return {
        "ok": True,
        "kernel": "STORE_MANAGER",
        "product_id": "retail",
        "product_name": "Stock List",
        "blocks": ["audit", "local_drive"],
        "authority": authority.label(4, "Stock List capability roster"),
    }


def _conflict(error: str, error_code: str, status: int = 409, **extra: Any) -> JSONResponse:
    body = {"ok": False, "error": error, "error_code": error_code}
    body.update(extra)
    return JSONResponse(status_code=status, content=body)


def _refusal(result: Dict[str, Any], status: int = 503) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={
            "ok": False,
            "error": result.get("error") or "refused",
            "error_code": result.get("error_code") or "refused",
            "block": result.get("block"),
        },
    )


def _save(cap: str, record: Dict[str, Any], tenant: str) -> Dict[str, Any]:
    return store.save(ROUTE_ENTITIES[cap], record, tenant_id=tenant)


def _create(cap: str):
    cls = MODELS[cap]

    def endpoint(request: Request, payload: Any = Body(default=None)) -> Any:
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="request body must be a JSON object")
        tenant = _tenant(request)
        data = security.clean_payload(payload)
        values = security.validate_fields(cls.FIELDS, cls.CONSTRAINTS, data)
        handler = HANDLERS[cap]

        if cap == "add_stock_item":
            existing = stock.canonical_latest(store.list_all("add_stock_item", tenant_id=tenant))
            result = handler.handle(values, {"existing": existing})
            if result.get("ok") is False:
                if result.get("error_code") == "duplicate_item":
                    return _conflict(
                        str(result.get("error")),
                        "duplicate_item",
                        status=409,
                        existing_id=result.get("existing_id"),
                    )
                return _refusal(result, status=422)

        elif cap == "update_item_quantity":
            existing = stock.canonical_latest(store.list_all("add_stock_item", tenant_id=tenant))
            result = handler.handle(values, {"existing": existing})
            if result.get("ok") is False:
                code = result.get("error_code")
                return _refusal(result, status=404 if code == "unknown_item" else 422)
            item_id = result.get("item_id")
            if item_id is not None:
                store.update(
                    "add_stock_item",
                    item_id,
                    {"quantity": result.get("quantity")},
                    tenant_id=tenant,
                )

        elif cap == "low_stock_list":
            items = stock.canonical_latest(store.list_all("add_stock_item", tenant_id=tenant))
            result = handler.handle(values, {"items": items})
            if result.get("ok") is False:
                return _refusal(result, status=422)

        else:
            result = handler.handle(values, {"tenant_id": tenant})
            if result.get("ok") is False:
                return _refusal(result)

        record = _save(cap, values, tenant)
        body: Dict[str, Any] = {
            "ok": True,
            "stored": record,
            "record": record,
            "id": record["id"],
        }
        for key in (
            "items",
            "count",
            "duplicate",
            "file_path",
            "authority",
            "as_of",
            "as_of_date",
            "limit",
            "items_checked",
            "item_key",
            "stock_status",
            "shortfall",
            "previous_quantity",
            "quantity",
            "audit_entry",
        ):
            if key in result:
                body[key] = result[key]
        return body

    endpoint.__name__ = "create_" + cap
    return endpoint


def _list(cap: str):
    def endpoint(request: Request) -> Dict[str, Any]:
        tenant = _tenant(request)
        rows = store.list_all(ROUTE_ENTITIES[cap], tenant_id=tenant)
        if cap == "add_stock_item":
            # The list shows the item once: identical declarations of one name
            # resolve to the latest declaration (its quantity is the current one).
            rows = stock.canonical_latest(rows)
        elif cap == "low_stock_list":
            # A stored evaluation carries the items that were short when it was
            # asked for, refreshed against the shelf as it is now.
            current = stock.canonical_latest(
                store.list_all("add_stock_item", tenant_id=tenant)
            )
            rows = [
                {
                    **row,
                    "items": formulas.low_stock_rows(current, row.get("max_items")),
                }
                for row in rows
            ]
        return {"ok": True, "items": rows, "total": len(rows)}

    endpoint.__name__ = "list_" + cap
    return endpoint


def _read(cap: str):
    def endpoint(record_id: int, request: Request) -> Any:
        tenant = _tenant(request)
        row = store.get(ROUTE_ENTITIES[cap], record_id, tenant_id=tenant)
        if row is None:
            raise HTTPException(status_code=404, detail="record not found")
        return {"ok": True, "record": row}

    endpoint.__name__ = "read_" + cap
    return endpoint


for _cap in MODELS:
    router.add_api_route(
        "/" + _cap,
        _create(_cap),
        methods=["POST"],
        name="create_" + _cap,
    )
    router.add_api_route(
        "/" + _cap,
        _list(_cap),
        methods=["GET"],
        name="list_" + _cap,
    )
    router.add_api_route(
        "/" + _cap + "/{record_id}",
        _read(_cap),
        methods=["GET"],
        name="read_" + _cap,
    )
