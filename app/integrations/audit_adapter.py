"""Adapter over the pulled audit block: hash-chained evidence for locked corrections and approval take-backs."""

from __future__ import annotations

from typing import Any

from factory_stamped.store_blocks import run

from app.config import settings
from app.core.errors import unavailable


def _database_url() -> str:
    url = settings.database_url()
    if not url:
        raise unavailable("DATA_DIR or DATABASE_URL is not set")
    return url


def log(
    customer_id: str,
    principal_id: str,
    action_name: str,
    *,
    resource_type: str,
    resource_id: str,
    details: dict[str, Any] | None = None,
    category: str = "system",
    status: str = "ok",
) -> dict[str, Any]:
    payload = {
        "action": "log",
        "tenant_id": customer_id,
        "principal_id": principal_id,
        "action_name": action_name,
        "resource_type": resource_type,
        "resource_id": resource_id,
        "category": category,
        "status": status,
        "database_url": _database_url(),
    }
    if details is not None:
        payload["details"] = details
    try:
        result = run("audit", **payload)
    except Exception as exc:  # noqa: BLE001 - never let audit silently disappear
        raise unavailable(f"The audit trail could not save the evidence: {exc}") from exc
    if not isinstance(result, dict) or result.get("status") != "success":
        raise unavailable(f"The audit trail could not save the evidence: {result}")
    return result


def verify_chain(customer_id: str, known: dict[str, Any] | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "action": "verify_chain",
        "tenant_id": customer_id,
        "database_url": _database_url(),
    }
    if known is not None:
        payload["known"] = known
    try:
        return run("audit", **payload)
    except Exception as exc:  # noqa: BLE001
        raise unavailable(f"The audit trail could not be verified: {exc}") from exc


def query(customer_id: str, **filters: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "action": "query",
        "tenant_id": customer_id,
        "database_url": _database_url(),
    }
    payload.update({key: value for key, value in filters.items() if value is not None})
    try:
        return run("audit", **payload)
    except Exception as exc:  # noqa: BLE001
        raise unavailable(f"The audit trail could not be read: {exc}") from exc
