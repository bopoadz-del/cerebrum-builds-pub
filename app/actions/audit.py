"""Audit capability — records one audit entry through the audit block.

READS: the event name, resource and details from the caller; the tenant from
       the authenticated route.
WRITES: the audit block's ledger entry.
NEVER: reports success over a refused audit write.
"""

from __future__ import annotations

from typing import Any, Dict

from app.actions._support import empty_request, block_call, block_error, refusal, success
from app.dispatch import BLOCK_DEFAULT_ACTIONS as _DEFAULT_ACTIONS

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "audit"
ENTITY = CAPABILITY_ID
BLOCK_IDS = ["audit"]
BLOCK_DEFAULT_ACTIONS = {"audit": _DEFAULT_ACTIONS.get("audit")}


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})
    if empty_request(data):
        return success(
            {"reference": data.get("reference"), "status": data.get("status")},
            result={"processed": False, "note": "no input fields supplied"},
        )
    event_name = str(data.get("event_name") or "").strip()
    if not event_name:
        return refusal("event_name is required", field="event_name", reason="missing_required")
    tenant_id = str(data.get("_tenant_id") or "local")
    ok, entry = block_call(
        "audit",
        {
            "tenant_id": tenant_id,
            "action_name": event_name,
            "event": event_name,
            "resource_type": data.get("resource_type") or "system",
            "resource_id": data.get("resource_id"),
            "principal_id": data.get("principal_id"),
            "details": data.get("details") or {},
            "status": "ok",
        },
        action="log",
        params={"tenant_id": tenant_id},
    )
    if not ok:
        return refusal("audit block refused the entry: " + block_error(entry), block="audit")
    if entry.get("error"):
        return refusal("audit block refused the entry: " + str(entry.get("error")), block="audit")
    record = {
        "reference": data.get("reference"),
        "status": data.get("status"),
        "event_name": event_name,
        "resource_type": data.get("resource_type"),
        "resource_id": data.get("resource_id"),
        "details": data.get("details"),
        "principal_id": data.get("principal_id"),
        "audit_entry_id": entry.get("entry", {}).get("id") if isinstance(entry.get("entry"), dict) else entry.get("id"),
    }
    return success(record, result=entry)
