"""audit: record a governance event through the Store's audit block.

Stock List reuses the platform audit block rather than growing its own trail.
The action surface is the block's own (log / query / export / verify_chain /
get_stats / tamper_check); an unknown action is refused by the block and the
capability fails closed instead of reporting success over it.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Optional

from app.dispatch import BLOCK_DEFAULT_ACTIONS, execute

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "audit"
ENTITY = "audit"
BLOCK_IDS: list = ["audit"]
BLOCK_DEFAULT_ACTIONS: Dict[str, Any] = {"audit": BLOCK_DEFAULT_ACTIONS["audit"]}
SCHEMA = "retail.stock.v1"

SCOPE = {
    "reads": ["caller input", "runtime config", "audit block database"],
    "writes": ["caller output", "audit block database", "route-persisted audit record"],
    "never": ["deleting audit history", "network calls"],
}


def _refuse(result: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "ok": False,
        "error": str(result.get("error") or "audit block refused the request"),
        "error_code": "block_refused",
        "block": "audit",
    }


def handle(
    payload: Optional[Dict[str, Any]] = None,
    context: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    data = dict(payload or {})
    # The tenant is resolved by the route from the authenticated principal and
    # handed in as context. The block keys its ledger by it, so one tenant can
    # never query or export another tenant's audit events.
    tenant_id = str((context or {}).get("tenant_id") or "local")
    action = str(data.get("action") or BLOCK_DEFAULT_ACTIONS["audit"] or "log")
    event = str(data.get("event") or "stock_list.activity")
    record = {
        "event": event,
        "action_name": event,
        "resource_type": str(data.get("resource_type") or "stock_item"),
        "details": str(data.get("details") or ""),
        "status": "ok",
        "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }

    result = execute(
        "audit",
        {"input": record},
        action=action,
        params={"tenant_id": tenant_id},
    )
    if result.get("status") in ("error", "failed") or result.get("error"):
        return _refuse(result)

    return {
        "ok": True,
        "action": action,
        "record": {
            "action": action,
            "event": event,
            "resource_type": record["resource_type"],
            "details": record["details"],
        },
        "id": None,
        "audit_entry": result.get("entry") or result.get("events") or result.get("verified"),
    }
