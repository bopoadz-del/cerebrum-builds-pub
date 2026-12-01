"""Interim payment certificates: value capture, lifecycle, net amount due."""

from __future__ import annotations

from app import domain
from app.authority import CERTIFIED, label
from app.formulas import net_amount_due


AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "payment_certificate_lifecycle"
BLOCK_IDS: list[str] = []

STAGES = ["draft", "submitted", "reviewed", "certified", "paid"]
NEXT_STAGE = {
    "draft": "submitted",
    "submitted": "reviewed",
    "reviewed": "certified",
    "certified": "paid",
    "paid": "paid",
}


def handle(payload: dict) -> dict:
    data = dict(payload or {})
    stage = domain.text(data.get("certificate_status"), "draft")
    if stage not in STAGES:
        return domain.refusal(
            "certificate_status", "not_allowed",
            "certificate_status must be one of the lifecycle stages", STAGES,
        )

    measured = domain.number(data.get("measured_value"))
    assessed = domain.number(data.get("assessed_value"), measured)
    previously = domain.number(data.get("previously_certified"))
    deductions = domain.number(data.get("deductions"))
    retention = domain.number(data.get("retention_amount"))
    delay = domain.number(data.get("delay_damages_amount"))
    due = net_amount_due(assessed, previously, deductions, retention, delay)

    result = {
        "certificate_number": domain.text(
            data.get("certificate_number"),
            "IPC-" + domain.text(data.get("reference"), "unreferenced"),
        ),
        "measured_value": round(measured, 2),
        "assessed_value": round(assessed, 2),
        "previously_certified": round(previously, 2),
        "deductions": round(deductions, 2),
        "retention": {"amount": round(retention, 2), "line": "retention deducted"},
        "delay_damages": {"amount": round(delay, 2), "line": "delay damages deducted"},
        "net_amount_due": due["net_amount_due"],
        "certificate_status": stage,
        "issued": stage in {"certified", "paid"},
        "next_status": NEXT_STAGE[stage],
        "basis": due["label"],
    }
    return {"ok": True, "result": result, **label(CERTIFIED)}
