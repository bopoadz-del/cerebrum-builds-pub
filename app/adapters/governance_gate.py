"""The governance_gate block: the requested-to-answered step, with refusal reasons kept."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException

from factory_stamped.store_blocks import run

ACTION_TYPE = "inspection_approval"


def _call(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        result = run("governance_gate", input=payload)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if not isinstance(result, dict):
        raise HTTPException(status_code=409, detail="the approval gate did not answer")
    return result


def create_request(site_team_id: Any, request_id: Any, requester_id: str, details: dict[str, Any] | None = None) -> str:
    payload: dict[str, Any] = {
        "action": "create_request",
        "tenant_id": str(site_team_id),
        "action_type": ACTION_TYPE,
        "target_id": str(request_id),
        "requester_id": requester_id,
    }
    if details:
        payload["details"] = details
    result = _call(payload)
    request = result.get("request") or {}
    return str(request.get("id") or "")


def approve(site_team_id: Any, request_id: Any, approver_id: str, gate_request_id: str | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "action": "approve",
        "tenant_id": str(site_team_id),
        "action_type": ACTION_TYPE,
        "target_id": str(request_id),
        "approver_id": approver_id,
    }
    if gate_request_id:
        payload["request_id"] = gate_request_id
    return _call(payload)


def reject(site_team_id: Any, request_id: Any, approver_id: str, reason: str, gate_request_id: str | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "action": "reject",
        "tenant_id": str(site_team_id),
        "action_type": ACTION_TYPE,
        "target_id": str(request_id),
        "approver_id": approver_id,
        "reason": reason,
    }
    if gate_request_id:
        payload["request_id"] = gate_request_id
    return _call(payload)


def require_approved(site_team_id: Any, request_id: Any) -> dict[str, Any]:
    return _call({
        "action": "require_approved",
        "tenant_id": str(site_team_id),
        "action_type": ACTION_TYPE,
        "target_id": str(request_id),
    })


def list_requests(site_team_id: Any, request_id: Any) -> dict[str, Any]:
    return _call({
        "action": "list_requests",
        "tenant_id": str(site_team_id),
        "action_type": ACTION_TYPE,
        "target_id": str(request_id),
        "status": "approved",
    })
