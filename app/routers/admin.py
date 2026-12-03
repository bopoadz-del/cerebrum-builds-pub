"""Kernel and capability discovery routes for the console."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from fastapi import APIRouter, Depends

from app.models import MODELS, entity_of, fields_for
from app.tenancy import Principal, require_principal

router = APIRouter()
ROOT = Path(__file__).resolve().parents[2]

JOBS: List[Dict[str, Any]] = [
    {
        "kernel": "COLLECTOR",
        "title": "Binding surveyor",
        "mandate": "Survey the Store and bind verified block ids.",
        "http_routes": ["/v1/catalog"],
        "agent": "COLLECTOR",
    },
    {
        "kernel": "CLONER",
        "title": "Block stocker",
        "mandate": "Stock locked blocks at their declared paths.",
        "http_routes": ["/v1/inventory"],
        "agent": "CLONER",
    },
    {
        "kernel": "WRITER",
        "title": "Platform manufacturer",
        "mandate": "Author the product tree and its capability handlers.",
        "http_routes": ["/v1/capabilities"],
        "agent": "WRITER",
    },
    {
        "kernel": "TESTER",
        "title": "Acceptance inspector",
        "mandate": "Run the gates and report typed findings.",
        "http_routes": ["/v1/gates"],
        "agent": "TESTER",
    },
    {
        "kernel": "STORE_MANAGER",
        "title": "Store registrar",
        "mandate": "Register provenance for the delivered platform.",
        "http_routes": ["/v1/provenance"],
        "agent": "STORE_MANAGER",
    },
]


def _lock() -> Dict[str, Any]:
    try:
        return json.loads((ROOT / "blocks.lock.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _input_schema(capability_id: str) -> Dict[str, Any]:
    properties: Dict[str, Any] = {}
    required: List[str] = []
    for field in fields_for(capability_id):
        name = field["name"]
        prop: Dict[str, Any] = {"type": "string"}
        if field.get("type") == "int":
            prop["type"] = "integer"
        elif field.get("type") == "float":
            prop["type"] = "number"
        elif field.get("type") == "bool":
            prop["type"] = "boolean"
        if field.get("allowed_values"):
            prop["enum"] = list(field["allowed_values"])
        properties[name] = prop
        if field.get("required"):
            required.append(name)
    return {"type": "object", "properties": properties, "required": required}


@router.get("/v1/jobs")
def jobs(principal: Principal = Depends(require_principal)):
    return {"jobs": JOBS}


@router.get("/v1/catalog")
def catalog(principal: Principal = Depends(require_principal)):
    lock = _lock()
    return {
        "kernel": "COLLECTOR",
        "blocks": sorted((lock.get("blocks") or {}).keys()),
        "kits": sorted((lock.get("kits") or {}).keys()),
    }


@router.get("/v1/inventory")
def inventory(principal: Principal = Depends(require_principal)):
    lock = _lock()
    return {
        "kernel": "CLONER",
        "lock": lock,
        "blocks": sorted((lock.get("blocks") or {}).keys()),
    }


@router.get("/v1/capabilities")
def capabilities(principal: Principal = Depends(require_principal)):
    items = []
    for capability_id in MODELS:
        fields = fields_for(capability_id)
        items.append(
            {
                "id": capability_id,
                "capability_id": capability_id,
                "entity": entity_of(capability_id),
                "fields": fields,
                "input_schema": _input_schema(capability_id),
                "routes": ["/v1/" + capability_id],
            }
        )
    return {"items": items, "total": len(items)}


@router.get("/v1/gates")
def gates(principal: Principal = Depends(require_principal)):
    return {
        "kernel": "TESTER",
        "runs_over_http": False,
        "gates": ["CODE", "PRODUCT", "STORE"],
    }


@router.get("/v1/provenance")
def provenance(principal: Principal = Depends(require_principal)):
    return {
        "kernel": "STORE_MANAGER",
        "blocks": _lock(),
        "product": "Construction Commercial Management Platform",
    }
