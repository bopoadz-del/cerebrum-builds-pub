"""HTTP surface: capability CRUD over the tenant-scoped store."""

from __future__ import annotations

import importlib
import typing
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Header, HTTPException

from app import store
from app.authority import label
from app.jobs import CAPABILITIES, JOBS
from app.models import MODELS
from app.tenancy import Unauthorized, require_tenant

router = APIRouter(prefix="/v1")

ROUTE_ENTITIES: Dict[str, str] = {
    item["id"]: item["entity"] for item in CAPABILITIES
}

_TYPE_NAMES = {str: "string", float: "number", int: "integer", bool: "boolean"}


def _principal(authorization: Optional[str]):
    try:
        return require_tenant(authorization)
    except Unauthorized as exc:
        raise HTTPException(status_code=401, detail=str(exc))


def _field_annotations(cls) -> Dict[str, Any]:
    try:
        return typing.get_type_hints(cls)
    except Exception:
        return {}


def _fields_for(capability_id: str) -> List[Dict[str, Any]]:
    cls = MODELS[capability_id]
    hints = _field_annotations(cls)
    constraints = getattr(cls, "CONSTRAINTS", {}) or {}
    out = []
    for name in getattr(cls, "FIELDS", []) or []:
        annotation = hints.get(name, str)
        entry: Dict[str, Any] = {
            "name": name,
            "type": _TYPE_NAMES.get(annotation, "string"),
        }
        if name in getattr(cls, "MONEY_FIELDS", []) or []:
            entry["format"] = "money"
        if name in getattr(cls, "QUANTITY_FIELDS", []) or []:
            entry["format"] = "quantity"
        entry.update(constraints.get(name) or {})
        out.append(entry)
    return out


def _record(capability_id: str, stored: Dict[str, Any]) -> Dict[str, Any]:
    return MODELS[capability_id].from_dict(stored).to_dict()


def _module(capability_id: str):
    try:
        return importlib.import_module("app.actions." + capability_id)
    except ModuleNotFoundError:
        raise HTTPException(status_code=404, detail="unknown capability: %s" % capability_id)


@router.get("/capabilities")
def capabilities(authorization: Optional[str] = Header(default=None, alias="Authorization")):
    _principal(authorization)
    items = []
    for item in CAPABILITIES:
        fields = _fields_for(item["id"])
        items.append({
            "id": item["id"],
            "entity": item["entity"],
            "fields": fields,
            "input_schema": {
                "type": "object",
                "properties": {f["name"]: f for f in fields},
            },
        })
    return {"ok": True, "items": items}


@router.get("/jobs")
def jobs(authorization: Optional[str] = Header(default=None, alias="Authorization")):
    _principal(authorization)
    return {"ok": True, "kernel": "COLLECTOR", "jobs": JOBS}


@router.get("/catalog")
def catalog(authorization: Optional[str] = Header(default=None, alias="Authorization")):
    _principal(authorization)
    return {"ok": True, "kernel": "COLLECTOR", "items": CAPABILITIES}


@router.get("/inventory")
def inventory(authorization: Optional[str] = Header(default=None, alias="Authorization")):
    _principal(authorization)
    from app.dispatch import LOCKED_PATHS

    return {"ok": True, "kernel": "CLONER", "lock": {"blocks": LOCKED_PATHS}}


@router.get("/gates")
def gates(authorization: Optional[str] = Header(default=None, alias="Authorization")):
    _principal(authorization)
    return {"ok": True, "kernel": "TESTER", "runs_over_http": False,
            "gates": ["CODE", "PRODUCT", "STORE"]}


@router.get("/provenance")
def provenance(authorization: Optional[str] = Header(default=None, alias="Authorization")):
    _principal(authorization)
    return {"ok": True, "kernel": "STORE_MANAGER", "sources": [], **label()}


@router.post("/{capability_id}")
def create(
    capability_id: str,
    payload: Any = Body(default={}),
    authorization: Optional[str] = Header(default=None, alias="Authorization"),
):
    principal = _principal(authorization)
    if not isinstance(payload, dict):
        raise HTTPException(status_code=422, detail="body must be a JSON object")
    module = _module(capability_id)
    outcome = module.handle(dict(payload))
    if not isinstance(outcome, dict):
        outcome = {"ok": False, "error": "handler returned a non-mapping"}
    if outcome.get("ok") is False:
        return outcome
    stored = store.save(capability_id, payload, tenant_id=principal.tenant_id)
    record = _record(capability_id, stored)
    return {
        "ok": True,
        "id": record.get("id"),
        "record": record,
        "result": outcome.get("result"),
        "label": outcome.get("label"),
    }


@router.get("/{capability_id}")
def list_records(
    capability_id: str,
    authorization: Optional[str] = Header(default=None, alias="Authorization"),
):
    principal = _principal(authorization)
    _module(capability_id)
    rows = store.list_all(capability_id, tenant_id=principal.tenant_id)
    items = [_record(capability_id, row) for row in rows]
    return {"ok": True, "items": items, "total": len(items)}


@router.get("/{capability_id}/{record_id}")
def get_record(
    capability_id: str,
    record_id: int,
    authorization: Optional[str] = Header(default=None, alias="Authorization"),
):
    principal = _principal(authorization)
    _module(capability_id)
    row = store.get(capability_id, record_id, tenant_id=principal.tenant_id)
    if row is None:
        raise HTTPException(status_code=404, detail="record not found")
    return {"ok": True, "id": record_id, "record": _record(capability_id, row)}
