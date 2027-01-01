"""Adapter around governance_gate: one request per damage charge and cost, approved by somebody other than the writer.

The block does not know who may approve; the product restricts the approver to the shop manager role before it calls,
and refuses a workshop or counter approval the block itself would have accepted.
"""

from __future__ import annotations

from factory_stamped.store_blocks import run as block_run

from .errors import Conflict

ACTION_TYPE = "damage_approval"


def _call(payload: dict) -> dict:
    try:
        return block_run("governance_gate", input=payload) or {}
    except Exception as exc:  # noqa: BLE001 - the block refuses with a reason
        raise Conflict(str(exc)) from None


def create_request(shop_id: str, damage_charge_id: str, requester_id: str, details: dict) -> dict:
    """Open a request for this charge and its cost. A pending one already standing stays the newest."""
    try:
        return block_run("governance_gate", input={
            "action": "create_request",
            "tenant_id": shop_id,
            "action_type": ACTION_TYPE,
            "target_id": damage_charge_id,
            "requester_id": requester_id,
            "details": details,
        }) or {}
    except Exception as exc:  # noqa: BLE001
        text = str(exc)
        if "already exists" in text and "pending" in text:
            listed = list_requests(shop_id, damage_charge_id, status="pending")
            if listed:
                return {"request": listed[-1]}
        raise Conflict(text) from None


def approve(shop_id: str, damage_charge_id: str, approver_id: str, request_id: str | None = None) -> dict:
    payload = {
        "action": "approve",
        "tenant_id": shop_id,
        "action_type": ACTION_TYPE,
        "target_id": damage_charge_id,
        "approver_id": approver_id,
    }
    if request_id:
        payload["request_id"] = request_id
    return _call(payload)


def reject(shop_id: str, damage_charge_id: str, approver_id: str, reason: str, request_id: str | None = None) -> dict:
    payload = {
        "action": "reject",
        "tenant_id": shop_id,
        "action_type": ACTION_TYPE,
        "target_id": damage_charge_id,
        "approver_id": approver_id,
        "reason": reason,
    }
    if request_id:
        payload["request_id"] = request_id
    return _call(payload)


def require_approved(shop_id: str, damage_charge_id: str) -> dict:
    """The gate: anything but an approved request in time is refused."""
    return _call({
        "action": "require_approved",
        "tenant_id": shop_id,
        "action_type": ACTION_TYPE,
        "target_id": damage_charge_id,
    })


def list_requests(shop_id: str, damage_charge_id: str, status: str | None = None) -> list[dict]:
    payload = {
        "action": "list_requests",
        "tenant_id": shop_id,
        "action_type": ACTION_TYPE,
        "target_id": damage_charge_id,
    }
    if status:
        payload["status"] = status
    got = _call(payload)
    return got.get("requests") or []
