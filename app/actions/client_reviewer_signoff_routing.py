"""Automatic routing of issued certificates to the client reviewer."""

from __future__ import annotations

from app import domain
from app.authority import CERTIFIED, label


AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "client_reviewer_signoff_routing"
BLOCK_IDS: list[str] = []

DECISIONS = ["pending", "approved", "rejected"]


def handle(payload: dict) -> dict:
    data = dict(payload or {})
    decision = domain.text(data.get("decision"), "pending")
    if decision not in DECISIONS:
        return domain.refusal(
            "decision", "not_allowed", "decision must be pending, approved or rejected", DECISIONS,
        )

    certificate = domain.text(data.get("certificate_reference"))
    reviewer = domain.text(data.get("reviewer"))
    if decision in {"approved", "rejected"} and not reviewer:
        return domain.refusal(
            "reviewer", "missing_required",
            "a reviewer decision must name the client reviewer who recorded it",
        )
    if decision in {"approved", "rejected"} and not certificate:
        return domain.refusal(
            "certificate_reference", "missing_required",
            "a reviewer decision must name the certificate it decides",
        )

    state = "awaiting_client_review" if decision == "pending" else "decision_recorded"
    result = {
        "certificate_reference": certificate,
        "routed_to": reviewer or "client_reviewer",
        "routing_state": state,
        "decision": decision,
        "decided_at": domain.text(data.get("decided_at")) or (
            domain.now_iso() if decision != "pending" else None
        ),
        "final": decision == "approved",
        "blocked_until_decision": decision == "pending",
        "reviewer_scope": "issued_certificates_only",
    }
    return {"ok": True, "result": result, **label(CERTIFIED)}
