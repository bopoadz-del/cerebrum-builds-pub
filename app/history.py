"""History routes for machines, bookings, contracts and invoices.

Reads record_versions and the tamper-evident audit entries newest first with who, when, the
old value, the new value and the reason; contract versions, payments, credits, refunds and
disputes are included where they belong. Viewer-scoped: the owner sees all tenant history; a
renter sees only their own bookings, contracts, invoices and machines on their own contracts,
otherwise 404. Entries are never deleted.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends

from . import audit_adapter, auth, db, scope, validation
from .errors import not_found
from .timeutil import parse_datetime

router = APIRouter()


def _loads(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, str):
        try:
            return json.loads(value)
        except Exception:
            return value
    return value


def _when_key(entry: dict[str, Any]) -> float:
    raw = entry.get("changed_at") or entry.get("when") or ""
    try:
        return parse_datetime(raw).timestamp()
    except Exception:
        return 0.0


def _versions(tdb: db.TenantDB, resource_type: str, resource_id: Any) -> list[dict[str, Any]]:
    rows = tdb.read("record_versions", {"resource_type": resource_type, "resource_id": str(resource_id)}, order="-id")
    out = []
    for row in rows:
        out.append({
            "source": "version", "version": row.get("version"), "action": row.get("action"),
            "field_name": row.get("field_name"), "changed_by": row.get("changed_by"),
            "changed_at": row.get("changed_at"), "who": row.get("changed_by"), "when": row.get("changed_at"),
            "old_value": _loads(row.get("old_value")), "new_value": _loads(row.get("new_value")),
            "reason": row.get("reason"),
        })
    return out


def _audit(tenant_id: str, resource_type: str, resource_id: Any) -> list[dict[str, Any]]:
    try:
        found = audit_adapter.query(tenant_id, resource_type=resource_type, resource_id=resource_id, limit=500)
    except Exception:
        return []
    out = []
    for event in found.get("events") or []:
        out.append({
            "source": "audit", "number": event.get("number"), "kind": event.get("kind"),
            "action": event.get("action"), "changed_by": event.get("principal_id"),
            "principal_id": event.get("principal_id"), "changed_at": event.get("happened_at"),
            "who": event.get("principal_id"), "when": event.get("happened_at"),
            "resource_type": event.get("resource_type"), "resource_id": event.get("resource_id"),
            "details": event.get("details"), "hash": event.get("hash"),
        })
    return out


def _merge(*groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen_ids: set[Any] = set()
    merged: list[dict[str, Any]] = []
    for group in groups:
        for entry in group:
            key = (entry.get("source"), entry.get("kind"), entry.get("id"), entry.get("number"),
                   entry.get("version"), entry.get("action"), entry.get("changed_at"),
                   entry.get("record_type"), entry.get("record_id"))
            if key in seen_ids:
                continue
            seen_ids.add(key)
            merged.append(entry)
    merged.sort(key=_when_key, reverse=True)
    return merged


def _machine_history(tdb: db.TenantDB, viewer: scope.Viewer, machine_id: int) -> list[dict[str, Any]]:
    return _merge(_versions(tdb, "machine", machine_id), _audit(viewer.tenant_id, "machine", machine_id))


@router.get("/machines/{id}/history")
def machine_history(id: str, viewer: Viewer = Depends(auth.require_viewer)) -> dict[str, Any]:
    machine_id = validation.parse_id(id, "id")
    scope.require_any(viewer, "fleet.read")
    tdb = db.tenant_db(viewer.tenant_id)
    scope.require_machine_view(tdb, viewer, machine_id)
    history = _machine_history(tdb, viewer, machine_id)
    return {"history": history, "count": len(history)}


@router.get("/bookings/{id}/history")
def booking_history(id: str, viewer: Viewer = Depends(auth.require_viewer)) -> dict[str, Any]:
    booking_id = validation.parse_id(id, "id")
    scope.require_any(viewer, "bookings.read")
    tdb = db.tenant_db(viewer.tenant_id)
    booking = scope.require_booking_view(tdb, viewer, booking_id)
    disputes = []
    for d in tdb.read("booking_disputes", {"booking_id": booking_id}, order="id"):
        disputes.append({
            "source": "record", "kind": "dispute", "id": d["id"], "status": d["status"],
            "reason": d["reason"], "decision": d.get("decision"), "decision_reason": d.get("decision_reason"),
            "changed_by": d.get("decided_by") or d.get("raised_by"),
            "who": d.get("decided_by") or d.get("raised_by"),
            "changed_at": d.get("decided_at") or d.get("raised_at"),
            "when": d.get("decided_at") or d.get("raised_at"),
            "credit_note_id": d.get("credit_note_id"), "same_person_decided": bool(d.get("same_person_decided")),
        })
    history = _merge(_versions(tdb, "booking", booking_id), _audit(viewer.tenant_id, "booking", booking_id), disputes)
    return {"history": history, "count": len(history)}


@router.get("/contracts/{id}/history")
def contract_history(id: str, viewer: Viewer = Depends(auth.require_viewer)) -> dict[str, Any]:
    contract_id = validation.parse_id(id, "id")
    scope.require_any(viewer, "contracts.respond")
    tdb = db.tenant_db(viewer.tenant_id)
    scope.require_contract_view(tdb, viewer, contract_id)
    versions = []
    for v in tdb.read("contract_versions", {"contract_id": contract_id}, order="id"):
        versions.append({
            "source": "contract_version", "version": v["version"], "action": v.get("decision"),
            "proposed_by": v.get("proposed_by"), "proposed_by_role": v.get("proposed_by_role"),
            "changed_by": v.get("proposed_by"), "who": v.get("proposed_by"),
            "changed_at": v.get("created_at"), "when": v.get("created_at"),
            "rate_basis": v.get("rate_basis"), "hourly_rate": v.get("hourly_rate"),
            "daily_rate": v.get("daily_rate"), "weekly_rate": v.get("weekly_rate"),
            "rate_effective_from": v.get("rate_effective_from"), "hire_start": v.get("hire_start"),
            "hire_end": v.get("hire_end"), "site_name": v.get("site_name"), "terms": v.get("terms"),
            "reason": v.get("reason"),
        })
    history = _merge(versions, _versions(tdb, "contract", contract_id), _audit(viewer.tenant_id, "contract", contract_id))
    return {"history": history, "count": len(history)}


@router.get("/invoices/{id}/history")
def invoice_history(id: str, viewer: Viewer = Depends(auth.require_viewer)) -> dict[str, Any]:
    invoice_id = validation.parse_id(id, "id")
    scope.require_any(viewer, "invoices.read")
    tdb = db.tenant_db(viewer.tenant_id)
    scope.require_invoice_view(tdb, viewer, invoice_id)
    records = []
    for p in tdb.read("payments", {"invoice_id": invoice_id}, order="id"):
        records.append({
            "source": "record", "kind": "payment", "id": p["id"], "action": "payment_recorded",
            "amount": p["amount"], "payment_date": p["payment_date"], "method": p["method"],
            "reference": p["reference"], "changed_by": p.get("recorded_by"), "who": p.get("recorded_by"),
            "changed_at": p.get("recorded_at"), "when": p.get("recorded_at"),
        })
    for r in tdb.read("refunds", {"invoice_id": invoice_id}, order="id"):
        records.append({
            "source": "record", "kind": "refund", "id": r["id"], "action": "refund_recorded",
            "amount": r["amount"], "refund_date": r["refund_date"], "method": r["method"],
            "reference": r["reference"], "credit_note_id": r.get("credit_note_id"),
            "changed_by": r.get("recorded_by"), "who": r.get("recorded_by"),
            "changed_at": r.get("recorded_at"), "when": r.get("recorded_at"),
        })
    for c in tdb.read("credit_notes", {"invoice_id": invoice_id}, order="id"):
        records.append({
            "source": "record", "kind": "credit_note", "id": c["id"], "action": "credit_note_created",
            "credit_number": c["credit_number"], "subtotal": c["subtotal"], "gst_amount": c["gst_amount"],
            "total_amount": c["total_amount"], "reason": c.get("reason"), "credit_source": c.get("source"),
            "changed_by": c.get("created_by"), "who": c.get("created_by"),
            "changed_at": c.get("created_at"), "when": c.get("created_at"),
        })
    history = _merge(records, _versions(tdb, "invoice", invoice_id), _audit(viewer.tenant_id, "invoice", invoice_id))
    return {"history": history, "count": len(history)}
