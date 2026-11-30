"""Pre- and post-hire inspection checklists feeding damage charges."""

from __future__ import annotations

from typing import Any, Dict

from app.actions._support import refusal, success
from app.block_inputs import default_block_action
from app.dispatch import block_failed, execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "condition_damage_reporting"
ENTITY = "condition_damage_reporting"
BLOCK_IDS = ["capture"]
BLOCK_DEFAULT_ACTIONS = {"capture": default_block_action("capture")}

CHECKLIST = ["fluids", "tyres_or_tracks", "hydraulics", "guards", "lights", "attachment"]


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})
    text = " ".join(str(data.get(k) or "") for k in ("damage_notes", "photo_refs", "condition_grade"))
    answer = execute("capture", {"text": text or "inspection"}, action=None)
    if block_failed(answer):
        return refusal(CAPABILITY_ID, str(answer.get("error") or "capture refused"))
    stage = data.get("inspection_stage") or "pre_hire"
    damage = str(data.get("damage_notes") or "").strip()
    charge = float(data.get("damage_charge") or 0.0) if damage else 0.0
    return success(
        CAPABILITY_ID, data,
        inspection_stage=stage,
        checklist=[{"item": item, "result": "checked"} for item in CHECKLIST],
        damage_recorded=bool(damage),
        damage_charge=charge,
        linked_hire=data.get("hire_id"),
        linked_customer=data.get("customer_id"),
    )
