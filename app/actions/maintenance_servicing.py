"""Service, repair and breakdown log with workshop downtime and cost."""

from __future__ import annotations

import uuid
from typing import Any, Dict

from app.actions._support import refusal, success
from app.block_inputs import default_block_action
from app.dispatch import block_failed, execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "maintenance_servicing"
ENTITY = "maintenance_servicing"
BLOCK_IDS = ["estate_maintenance"]
BLOCK_DEFAULT_ACTIONS = {"estate_maintenance": default_block_action("estate_maintenance")}


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})
    title = str(data.get("reference") or f"service-{uuid.uuid4().hex[:8]}")
    answer = execute(
        "estate_maintenance",
        action=BLOCK_DEFAULT_ACTIONS.get("estate_maintenance"),
        title=title,
    )
    if block_failed(answer):
        return refusal(CAPABILITY_ID, str(answer.get("error") or "estate_maintenance refused"))
    kind = data.get("service_type") or "service"
    start = data.get("downtime_start")
    end = data.get("downtime_end")
    blocks_bookings = bool(start and end)
    return success(
        CAPABILITY_ID, data,
        work_order=title,
        service_type=kind,
        cost=float(data.get("cost") or 0.0),
        workshop_downtime={"start": start, "end": end, "blocks_bookings": blocks_bookings},
        due_alert=bool(data.get("service_date")),
    )
