"""Adapter over the pulled governance_gate block for distinct-person decisions and their kept listings."""

from __future__ import annotations

from typing import Any

from factory_stamped.store_blocks import run

from app.core.errors import AppError, conflict, forbidden

_GATE_EXPIRES_SECONDS = 30 * 24 * 60 * 60


def _gate(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        result = run("governance_gate", input=payload)
    except RuntimeError as exc:
        message = str(exc)
        lowered = message.lower()
        if "self-approval" in lowered or "nobody decides on a request of their own" in lowered:
            raise forbidden("Nobody decides on a request of their own") from exc
        if "already exists" in lowered or "pending" in lowered:
            raise conflict(message) from exc
        if "requires an approved request" in lowered or "refused" in lowered:
            raise conflict(f"The approval gate refused: {message}") from exc
        raise AppError(409, f"The approval gate refused: {message}") from exc
    return result if isinstance(result, dict) else {}


def create_request(
    customer_id: str,
    action_type: str,
    target_id: str,
    requester_id: str,
    *,
    details: dict[str, Any] | None = None,
    expires_in_seconds: int | None = _GATE_EXPIRES_SECONDS,
    single_use: bool = True,
) -> str:
    payload: dict[str, Any] = {
        "action": "create_request",
        "tenant_id": customer_id,
        "action_type": action_type,
        "target_id": target_id,
        "requester_id": requester_id,
        "required_approvers": 1,
        "single_use": bool(single_use),
    }
    if expires_in_seconds is not None:
        payload["expires_in_seconds"] = expires_in_seconds
    if details:
        payload["details"] = details
    result = _gate(payload)
    request = result.get("request") or {}
    request_id = request.get("id") or result.get("request_id")
    if not request_id:
        raise AppError(409, "The approval gate did not return a request")
    return str(request_id)


def approve(
    customer_id: str,
    action_type: str,
    target_id: str,
    approver_id: str,
    request_id: str | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "action": "approve",
        "tenant_id": customer_id,
        "action_type": action_type,
        "target_id": target_id,
        "approver_id": approver_id,
    }
    if request_id:
        payload["request_id"] = request_id
    return _gate(payload)


def reject(
    customer_id: str,
    action_type: str,
    target_id: str,
    approver_id: str,
    reason: str,
    request_id: str | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "action": "reject",
        "tenant_id": customer_id,
        "action_type": action_type,
        "target_id": target_id,
        "approver_id": approver_id,
        "reason": reason,
    }
    if request_id:
        payload["request_id"] = request_id
    return _gate(payload)


def require_approved(customer_id: str, action_type: str, target_id: str) -> dict[str, Any]:
    payload = {
        "action": "require_approved",
        "tenant_id": customer_id,
        "action_type": action_type,
        "target_id": target_id,
        "required_approvers": 1,
    }
    return _gate(payload)


def list_requests(
    customer_id: str,
    *,
    action_type: str | None = None,
    target_id: str | None = None,
    status: str | None = None,
) -> list[dict[str, Any]]:
    payload: dict[str, Any] = {"action": "list_requests", "tenant_id": customer_id}
    if action_type is not None:
        payload["action_type"] = action_type
    if target_id is not None:
        payload["target_id"] = target_id
    if status is not None:
        payload["status"] = status
    result = _gate(payload)
    return list(result.get("requests") or [])


def decide_distinct(
    customer_id: str,
    action_type: str,
    target_id: str,
    requester_id: str,
    decider_id: str,
    *,
    approved: bool,
    reason: str,
    details: dict[str, Any] | None = None,
) -> str:
    """A distinct-person decision: create the request, decide it, and require approval when passed."""
    request_id = create_request(
        customer_id,
        action_type,
        target_id,
        requester_id,
        details=details,
    )
    if approved:
        approve(customer_id, action_type, target_id, decider_id, request_id)
        require_approved(customer_id, action_type, target_id)
    else:
        reject(customer_id, action_type, target_id, decider_id, reason, request_id)
    return request_id
