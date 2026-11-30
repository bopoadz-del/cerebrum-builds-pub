"""Machine and public-liability document analysis."""

from __future__ import annotations

from typing import Any, Dict

from app.actions._support import refusal, success
from app.dispatch import block_failed, execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "insurance"
ENTITY = "insurance"
BLOCK_IDS = ["insurance"]
BLOCK_DEFAULT_ACTIONS = {"insurance": None}


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})
    text = str(data.get("summary") or data.get("cover_type") or data.get("policy_number") or "insurance policy")
    answer = execute("insurance", text, action=None)
    if block_failed(answer):
        return refusal(CAPABILITY_ID, str(answer.get("error") or "insurance refused"))
    analysis = answer.get("result") if isinstance(answer.get("result"), dict) else {}
    metrics = analysis.get("metrics") if isinstance(analysis.get("metrics"), dict) else {}
    return success(
        CAPABILITY_ID, data,
        policy_number=data.get("policy_number") or data.get("reference"),
        document_type=analysis.get("document_type") or "policy",
        cover_type=data.get("cover_type"),
        metrics=metrics,
        risk_scores=analysis.get("risk_scores") or {},
        authority="certified",
    )
