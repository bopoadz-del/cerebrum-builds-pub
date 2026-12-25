"""Adapter over transaction_state_machine.

Mirrors the booking lifecycle on the vertical ``order`` (customer = renter, provider = owner,
system = the product) and the contract lifecycle on the vertical ``transaction``. Every
transition carries a stable transition id so a replay of the same step returns the recorded
outcome instead of acting twice. Trails live in the block's file under DATA_DIR; the product
database stays authoritative for reads and every decision.
"""

from __future__ import annotations

from typing import Any

from factory_stamped import store_blocks

from .timeutil import now_iso


def _state_block(**kwargs: Any) -> dict[str, Any] | None:
    try:
        out = store_blocks.run("transaction_state_machine", **kwargs)
    except Exception as exc:
        return {"status": "error", "error": str(exc)}
    return out if isinstance(out, dict) else None


def _transition(entity_id: str, vertical: str, event: str, actor: str, transition_id: str) -> dict[str, Any] | None:
    out = _state_block(
        operation="transition", entity_id=entity_id, vertical=vertical,
        event=event, actor=actor, transition_id=transition_id, timestamp=now_iso(),
    )
    if isinstance(out, dict) and out.get("status") == "success":
        return out
    return out if isinstance(out, dict) else None


def _booking_entity(tenant_id: str, booking_id: Any) -> str:
    return f"{tenant_id}:booking:{booking_id}"


def _contract_entity(tenant_id: str, contract_id: Any, version: int) -> str:
    return f"{tenant_id}:contract:{contract_id}:v{version}"


def booking_created(tenant_id: str, booking_id: Any) -> dict[str, Any] | None:
    return _transition(_booking_entity(tenant_id, booking_id), "order", "accept", "provider", f"booking:{booking_id}:created")


def booking_departed(tenant_id: str, booking_id: Any) -> dict[str, Any] | None:
    entity = _booking_entity(tenant_id, booking_id)
    _transition(entity, "order", "prepare_done", "provider", f"booking:{booking_id}:depart:prepare")
    return _transition(entity, "order", "pickup", "provider", f"booking:{booking_id}:depart:pickup")


def booking_cancelled(tenant_id: str, booking_id: Any) -> dict[str, Any] | None:
    return _transition(_booking_entity(tenant_id, booking_id), "order", "cancel", "provider", f"booking:{booking_id}:cancel")


def booking_checked_in(tenant_id: str, booking_id: Any) -> dict[str, Any] | None:
    return _transition(_booking_entity(tenant_id, booking_id), "order", "deliver", "provider", f"booking:{booking_id}:checkin")


def booking_closed(tenant_id: str, booking_id: Any) -> dict[str, Any] | None:
    return _transition(_booking_entity(tenant_id, booking_id), "order", "review", "customer", f"booking:{booking_id}:close")


def booking_disputed(tenant_id: str, booking_id: Any, actor_role: str) -> dict[str, Any] | None:
    actor = "provider" if actor_role == "owner" else "customer"
    return _transition(_booking_entity(tenant_id, booking_id), "order", "dispute", actor, f"booking:{booking_id}:dispute:{actor}")


def booking_dispute_decided(tenant_id: str, booking_id: Any, decision: str, dispute_id: Any) -> dict[str, Any] | None:
    event = "resolve_refund" if decision == "for_renter" else "resolve_release"
    return _transition(_booking_entity(tenant_id, booking_id), "order", event, "platform",
                       f"booking:{booking_id}:dispute:{dispute_id}:{decision}")


def contract_version_proposed(tenant_id: str, contract_id: Any, version: int) -> dict[str, Any] | None:
    return _transition(_contract_entity(tenant_id, contract_id, version), "transaction", "post_offers", "provider",
                       f"contract:{contract_id}:v{version}:post_offers")


def contract_accepted(tenant_id: str, contract_id: Any, version: int) -> dict[str, Any] | None:
    return _transition(_contract_entity(tenant_id, contract_id, version), "transaction", "accept_offer", "customer",
                       f"contract:{contract_id}:v{version}:accept")


def contract_refused(tenant_id: str, contract_id: Any, version: int) -> dict[str, Any] | None:
    return _transition(_contract_entity(tenant_id, contract_id, version), "transaction", "cancel", "customer",
                       f"contract:{contract_id}:v{version}:refuse")


def contract_withdrawn(tenant_id: str, contract_id: Any, version: int) -> dict[str, Any] | None:
    return _transition(_contract_entity(tenant_id, contract_id, version), "transaction", "cancel", "provider",
                       f"contract:{contract_id}:v{version}:withdraw")


def contract_closed(tenant_id: str, contract_id: Any, version: int) -> dict[str, Any] | None:
    return _transition(_contract_entity(tenant_id, contract_id, version), "transaction", "cancel", "provider",
                       f"contract:{contract_id}:v{version}:close")
