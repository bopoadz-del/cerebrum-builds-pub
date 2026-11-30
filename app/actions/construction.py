"""Construction document analysis (quantities, materials, clauses)."""

from __future__ import annotations

from typing import Any, Dict

from app.actions._support import refusal, success
from app.dispatch import block_failed, execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "construction"
ENTITY = "construction"
BLOCK_IDS = ["construction"]
BLOCK_DEFAULT_ACTIONS = {"construction": None}


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})
    text = str(data.get("summary") or data.get("document_type") or data.get("reference") or "construction document")
    answer = execute("construction", text, action=None)
    if block_failed(answer):
        return refusal(CAPABILITY_ID, str(answer.get("error") or "construction refused"))
    analysis = answer.get("result") if isinstance(answer.get("result"), dict) else {}
    quantities = analysis.get("quantities") or {}
    return success(
        CAPABILITY_ID, data,
        document_type=analysis.get("document_type") or data.get("document_type") or "generic",
        quantities=quantities,
        floor_area_m2=quantities.get("floor_area_m2", data.get("floor_area_m2")),
        concrete_volume_m3=quantities.get("concrete_volume_m3", data.get("concrete_volume_m3")),
        steel_weight_kg=quantities.get("steel_weight_kg", data.get("steel_weight_kg")),
        authority="certified",
    )
