"""Write every create, change, assignment, status move, correction, approval,
cancellation and account action to the hash-chained audit trail."""
from __future__ import annotations

from typing import Any

from app.money import business_now_iso
from app.adapters import audit_adapter, audit_chain_adapter


ALLOWED_RESOURCE_TYPES = {
    "work_order", "building", "owner", "asset", "invoice", "contractor",
    "contractor_cover", "budget", "cost_import", "budget_import", "stock",
    "part", "store", "notification", "qa", "report", "user", "tenant",
}


def log_event(
    tenant_id: str,
    principal_id: str | None,
    action: str,
    resource_type: str,
    resource_id: str | None = None,
    *,
    before: Any = None,
    after: Any = None,
    reason: str | None = None,
    status: str = "ok",
    category: str = "change",
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    details: dict[str, Any] = {"at_local": business_now_iso()}
    if before is not None:
        details["before"] = before
    if after is not None:
        details["after"] = after
    if reason is not None:
        details["reason"] = reason
    if extra:
        details.update(extra)
    return audit_adapter.record(
        tenant_id,
        str(principal_id or "system"),
        action,
        business_now_iso(),
        resource_type=resource_type if resource_type in ALLOWED_RESOURCE_TYPES else None,
        resource_id=str(resource_id) if resource_id is not None else None,
        details=details,
        status=status,
        category=category,
    )


def log_evidence(
    tenant_id: str,
    principal_id: str | None,
    execution_id: str,
    action_type: str,
    payload: Any = None,
    result: Any = None,
) -> dict[str, Any]:
    return audit_chain_adapter.record_evidence(
        tenant_id,
        str(principal_id or "system"),
        execution_id,
        action_type,
        payload=payload,
        result=result,
        when=business_now_iso(),
    )
