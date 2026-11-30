"""Fleet asset register: 85 individually tracked machines with status history."""

from __future__ import annotations

import uuid
from typing import Any, Dict

from app.actions._support import refusal, success
from app.block_inputs import default_block_action
from app.dispatch import block_failed, execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "fleet_asset_register"
ENTITY = "fleet_asset_register"
BLOCK_IDS = ["estate_registry"]
BLOCK_DEFAULT_ACTIONS = {"estate_registry": default_block_action("estate_registry")}


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})
    asset_number = str(data.get("asset_number") or data.get("reference") or "asset")
    registry_id = f"{asset_number}-{uuid.uuid4().hex[:10]}"
    history = [{
        "machine_status": data.get("machine_status") or "available",
        "meter_hours": data.get("meter_hours"),
        "recorded_at": data.get("registration_expiry"),
    }]
    answer = execute(
        "estate_registry",
        {"action": "create", "id": registry_id,
         "data": {"reference": data.get("reference"), "machine_type": data.get("machine_type")}},
        action=BLOCK_DEFAULT_ACTIONS.get("estate_registry"),
        id=registry_id,
    )
    if block_failed(answer):
        return refusal(CAPABILITY_ID, str(answer.get("error") or "estate_registry refused"))
    return success(
        CAPABILITY_ID, data,
        asset_number=asset_number,
        registry_id=registry_id,
        status_history=history,
        machine_status=data.get("machine_status") or "available",
    )
