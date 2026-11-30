"""Delivery and pickup run sheets by day, truck/driver or subcontractor."""

from __future__ import annotations

import datetime as _dt
from typing import Any, Dict

from app import store, tenancy
from app.actions._support import refusal, success

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "delivery_pickup_scheduling"
ENTITY = "delivery_pickup_scheduling"
BLOCK_IDS = []
BLOCK_DEFAULT_ACTIONS = {}


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})
    direction = data.get("direction") or "delivery"
    if direction not in ("delivery", "pickup"):
        return refusal(CAPABILITY_ID, "direction must be delivery or pickup",
                       field="direction", reason="not_allowed",
                       allowed=["delivery", "pickup"])
    run_date = str(data.get("run_date") or _dt.date.today().isoformat())[:10]
    tenant = tenancy.current_tenant() or tenancy.DEFAULT_TENANT
    todays = [row for row in store.list_all(ENTITY, tenant_id=tenant)
              if str(row.get("run_date") or "")[:10] == run_date]
    assigned = data.get("subcontractor") or data.get("driver") or data.get("truck")
    run_sheet = [
        {"sequence": i + 1, "machine_id": row.get("machine_id"),
         "direction": row.get("direction"), "customer_id": row.get("customer_id")}
        for i, row in enumerate(todays)
    ] + [{"sequence": len(todays) + 1, "machine_id": data.get("machine_id"),
          "direction": direction, "customer_id": data.get("customer_id")}]
    return success(
        CAPABILITY_ID, data,
        run_date=run_date,
        direction=direction,
        assigned_to=assigned,
        run_sheet=run_sheet,
        printable=True,
    )
