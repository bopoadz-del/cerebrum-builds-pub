"""Adapter over the governance_gate Store block for damage and waiver decisions.

Requester and approver ids come from the signed-in session, one-use requests,
reasons are kept and the current request id is passed.  Self-approval is
refused by the gate when another active manager exists; for a one-manager shop
the product records that same person's decision itself with self_approved=true.
"""

from __future__ import annotations

from factory_stamped.store_blocks import run


class ApprovalsRefused(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _call(payload: dict) -> dict:
    try:
        return run("governance_gate", input=payload)
    except Exception as exc:  # noqa: BLE001 - the block refuses with its reason
        raise ApprovalsRefused(str(exc)) from exc


def create_request(shop_id: str, action_type: str, target_id: str, requester_id: str, details: dict | None = None) -> dict:
    payload = {
        "action": "create_request",
        "tenant_id": shop_id,
        "action_type": action_type,
        "target_id": target_id,
        "requester_id": requester_id,
        "single_use": True,
    }
    if details is not None:
        payload["details"] = details
    answer = _call(payload)
    request = answer.get("request") if isinstance(answer, dict) else None
    if not isinstance(request, dict):
        raise ApprovalsRefused("the gate did not make a request")
    return request


def approve(shop_id: str, action_type: str, target_id: str, approver_id: str, request_id: str | None = None) -> dict:
    payload = {
        "action": "approve",
        "tenant_id": shop_id,
        "action_type": action_type,
        "target_id": target_id,
        "approver_id": approver_id,
    }
    if request_id:
        payload["request_id"] = request_id
    answer = _call(payload)
    return answer.get("request") or {}


def reject(shop_id: str, action_type: str, target_id: str, approver_id: str, reason: str, request_id: str | None = None) -> dict:
    payload = {
        "action": "reject",
        "tenant_id": shop_id,
        "action_type": action_type,
        "target_id": target_id,
        "approver_id": approver_id,
        "reason": reason,
    }
    if request_id:
        payload["request_id"] = request_id
    answer = _call(payload)
    return answer.get("request") or {}


def require_approved(shop_id: str, action_type: str, target_id: str) -> bool:
    try:
        answer = run(
            "governance_gate",
            input={
                "action": "require_approved",
                "tenant_id": shop_id,
                "action_type": action_type,
                "target_id": target_id,
            },
        )
    except Exception:  # noqa: BLE001 - fail-closed: no approved request means no
        return False
    return bool(isinstance(answer, dict) and answer.get("approved"))
