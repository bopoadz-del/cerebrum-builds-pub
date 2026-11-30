"""HTTP routes over the capability actions.

Every /v1 route requires a bearer principal. The route owns persistence:
it saves the request under the caller's tenant and returns the stored
record; a handler never touches the store itself.
"""

from __future__ import annotations

import importlib
from typing import Any, Dict, List

from fastapi import APIRouter, Body, Depends
from fastapi.responses import JSONResponse

from app import authority, formulas, store
from app.jobs import CAPABILITIES, jobs_payload
from app.models import CAPABILITY_IDS, MODELS
from app.money_settings import MoneySettingMissing
from app.placeholders import PLACEHOLDER_CONNECTORS, refusal_body
from app.security import require_principal
from app.tenancy import Tenant

router = APIRouter()

ROUTE_ENTITIES: Dict[str, str] = {capability: capability for capability in CAPABILITY_IDS}


def _module(capability_id: str):
    return importlib.import_module("app.actions." + capability_id)


def _reject(field: str, reason: str, message: str, allowed: List[Any] | None = None) -> JSONResponse:
    import json as _json

    body: Dict[str, Any] = {
        "ok": False,
        "error": message,
        "rejected_field": field,
        "rejection_reason": reason,
    }
    if allowed is not None:
        body["allowed_values"] = list(allowed)
    headers = {
        "X-Rejected-Field": _json.dumps(field),
        "X-Rejection-Reason": reason,
    }
    if allowed is not None:
        headers["X-Allowed-Values"] = _json.dumps(list(allowed))
    return JSONResponse(status_code=422, content=body, headers=headers)


def _validate(capability_id: str, payload: Dict[str, Any]) -> JSONResponse | None:
    cls = MODELS[capability_id]
    constraints = getattr(cls, "CONSTRAINTS", {}) or {}
    for name in cls.FIELDS:
        rules = constraints.get(name) or {}
        value = payload.get(name)
        missing = value is None or (isinstance(value, str) and not value.strip())
        if rules.get("required") and missing:
            return _reject(name, "missing_required", "%s is required" % name)
        if missing:
            continue
        allowed = rules.get("allowed_values")
        if allowed and value not in allowed:
            return _reject(
                name,
                "not_allowed",
                "%s must be one of: %s" % (name, ", ".join(str(item) for item in allowed)),
                allowed=list(allowed),
            )
        low = rules.get("min")
        if low is not None and isinstance(value, (int, float)) and not isinstance(value, bool) and value < low:
            return _reject(name, "out_of_range", "%s must be >= %s" % (name, low))
        high = rules.get("max")
        if high is not None and isinstance(value, (int, float)) and not isinstance(value, bool) and value > high:
            return _reject(name, "out_of_range", "%s must be <= %s" % (name, high))
    return None


def _unavailable(capability_id: str) -> JSONResponse:
    return JSONResponse(status_code=503, content=refusal_body(capability_id))


def _derived(capability_id: str, payload: Dict[str, Any], record: Dict[str, Any]) -> Dict[str, Any]:
    """Evaluate every derived field the capability's spec declares."""
    cls = MODELS[capability_id]
    computed: Dict[str, Any] = {}
    values: Dict[str, Any] = dict(payload or {})
    values.update(record or {})
    for name, decl in (getattr(cls, "DERIVED_FIELDS", {}) or {}).items():
        inputs: Dict[str, Any] = {}
        for arg in decl.get("args") or []:
            if arg in values:
                inputs[arg] = values[arg]
            elif arg in computed and computed[arg].get("computed"):
                inputs[arg] = computed[arg]["value"]
        outcome = formulas.evaluate(decl.get("formula"), inputs)
        computed[name] = outcome
        if outcome.get("computed"):
            values[name] = outcome["value"]
    return computed


def _labels(
    capability_id: str,
    payload: Dict[str, Any],
    record: Dict[str, Any],
    computed: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    return authority.label_answer(
        capability_id,
        MODELS[capability_id],
        record,
        payload=payload,
        computed=computed or {},
        unavailable_reason=(
            "declared placeholder connector is not configured"
            if PLACEHOLDER_CONNECTORS.get(capability_id)
            else None
        ),
    )


@router.get("/v1/capabilities")
def capabilities(tenant: Tenant = Depends(require_principal)) -> Dict[str, Any]:
    items = []
    for capability in CAPABILITY_IDS:
        cls = MODELS[capability]
        constraints = getattr(cls, "CONSTRAINTS", {}) or {}
        items.append(
            {
                "id": capability,
                "capability_id": capability,
                "entity": ROUTE_ENTITIES[capability],
                "fields": [
                    {
                        "name": name,
                        "type": type(getattr(cls, name, "")).__name__,
                        **({k: v for k, v in (constraints.get(name) or {}).items()}),
                    }
                    for name in cls.FIELDS
                ],
            }
        )
    return {"ok": True, "items": items, "tenant_id": tenant.tenant_id}


@router.get("/v1/jobs")
def jobs(tenant: Tenant = Depends(require_principal)) -> Dict[str, Any]:
    return jobs_payload()


@router.get("/v1/catalog")
def catalog(tenant: Tenant = Depends(require_principal)) -> Dict[str, Any]:
    return {"ok": True, "kernel": "COLLECTOR", "capabilities": CAPABILITIES}


@router.get("/v1/inventory")
def inventory(tenant: Tenant = Depends(require_principal)) -> Dict[str, Any]:
    from app.dispatch import LOCKED_BLOCKS

    return {
        "ok": True,
        "kernel": "CLONER",
        "blocks": sorted(LOCKED_BLOCKS),
        "lock": "blocks.lock.json",
    }


@router.get("/v1/gates")
def gates(tenant: Tenant = Depends(require_principal)) -> Dict[str, Any]:
    return {
        "ok": True,
        "kernel": "TESTER",
        "runs_over_http": False,
        "gates": ["workspace_compiles", "writer_behaviour", "round_trip"],
    }


@router.get("/v1/provenance")
def provenance(tenant: Tenant = Depends(require_principal)) -> Dict[str, Any]:
    return {
        "ok": True,
        "kernel": "STORE_MANAGER",
        "product": "delivery-services",
        "blueprint": "docs/provenance/provenance.json",
    }


@router.post("/v1/{capability_id}")
def create_record(
    capability_id: str,
    payload: Dict[str, Any] = Body(default_factory=dict),
    tenant: Tenant = Depends(require_principal),
):
    if capability_id not in ROUTE_ENTITIES:
        return JSONResponse(status_code=404, content={"ok": False, "error": "unknown capability"})
    if PLACEHOLDER_CONNECTORS.get(capability_id):
        return _unavailable(capability_id)

    invalid = _validate(capability_id, dict(payload or {}))
    if invalid is not None:
        return invalid

    request_payload = dict(payload or {})
    module = _module(capability_id)
    try:
        outcome = module.handle({**request_payload, "_tenant_id": tenant.tenant_id})
    except MoneySettingMissing as exc:
        return JSONResponse(
            status_code=503,
            content={
                "ok": False,
                "error": str(exc),
                "error_kind": "unavailable",
                "settings": [str(exc).split("(")[-1].rstrip(")")] if "(" in str(exc) else [],
            },
        )
    if not isinstance(outcome, dict):
        return JSONResponse(status_code=500, content={"ok": False, "error": "handler returned no mapping"})
    if outcome.get("ok") is False:
        return JSONResponse(status_code=200, content=outcome)

    handler_record = outcome.get("record") if isinstance(outcome.get("record"), dict) else {}
    persistable = dict(request_payload)
    for name in MODELS[capability_id].FIELDS:
        if name in handler_record and handler_record[name] is not None:
            persistable[name] = handler_record[name]
    derived = _derived(capability_id, persistable, handler_record)
    stored = store.save(ROUTE_ENTITIES[capability_id], persistable, tenant_id=tenant.tenant_id)
    view = {**stored, **{k: v for k, v in handler_record.items() if k not in stored}}
    for name, outcome_value in derived.items():
        if outcome_value.get("computed"):
            view[name] = outcome_value["value"]
    response: Dict[str, Any] = {
        "ok": True,
        "stored": stored,
        "record": view,
        "id": stored.get("id"),
        "computed": derived,
        "authority": _labels(capability_id, request_payload, view, derived),
    }
    for key in ("result", "blocks_unavailable", "settings"):
        if key in outcome:
            response[key] = outcome[key]
    return response


@router.get("/v1/{capability_id}")
def list_records(capability_id: str, tenant: Tenant = Depends(require_principal)):
    if capability_id not in ROUTE_ENTITIES:
        return JSONResponse(status_code=404, content={"ok": False, "error": "unknown capability"})
    rows = store.list_all(ROUTE_ENTITIES[capability_id], tenant_id=tenant.tenant_id)
    labelled = []
    for row in rows:
        computed = _derived(capability_id, row, row)
        labels = _labels(capability_id, row, row, computed)
        labelled.append({**row, "computed": computed, "authority": labels})
    return {"ok": True, "items": rows, "count": len(rows), "labelled_items": labelled}


@router.get("/v1/{capability_id}/{record_id}")
def get_record(capability_id: str, record_id: int, tenant: Tenant = Depends(require_principal)):
    if capability_id not in ROUTE_ENTITIES:
        return JSONResponse(status_code=404, content={"ok": False, "error": "unknown capability"})
    row = store.get(ROUTE_ENTITIES[capability_id], record_id, tenant_id=tenant.tenant_id)
    if row is None:
        return JSONResponse(status_code=404, content={"ok": False, "error": "record not found"})
    computed = _derived(capability_id, row, row)
    return {
        "ok": True,
        "record": row,
        "id": row.get("id"),
        "computed": computed,
        "authority": _labels(capability_id, row, row, computed),
    }
