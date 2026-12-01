"""Retention auto-calculated from configured settings, never assumed."""

from __future__ import annotations

from app import domain
from app.authority import FORMULAS, label
from app.formulas import retention_amount as compute_retention


AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "retention_auto_calculation"
BLOCK_IDS: list[str] = []

TRIGGERS = ["none", "practical_completion", "defects_liability_expiry"]


def handle(payload: dict) -> dict:
    data = dict(payload or {})
    certified = domain.number(data.get("certified_amount"))
    prior = domain.number(data.get("previously_retained"))
    cap = domain.number(data.get("retention_cap"))
    trigger = domain.text(data.get("release_trigger"), "none")
    if trigger not in TRIGGERS:
        return domain.refusal(
            "release_trigger", "not_allowed",
            "release_trigger must be one of the configured triggers", TRIGGERS,
        )

    raw_rate = data.get("retention_rate")
    configured = raw_rate not in (None, "")
    rate = domain.number(raw_rate, 0.0)
    if configured:
        computed = compute_retention(certified, rate, cap, prior)
    else:
        computed = {
            "retention_amount": 0.0,
            "ledger_balance": round(prior, 2),
            "label": "not configured: no retention figure assumed",
        }

    release = 0.0
    if trigger != "none":
        requested = domain.number(data.get("release_amount"), computed["ledger_balance"])
        release = min(requested, computed["ledger_balance"])

    result = {
        "certificate_reference": domain.text(data.get("certificate_reference")),
        "certified_amount": round(certified, 2),
        "retention_rate": rate if configured else None,
        "retention_configured": configured,
        "retention_amount": computed["retention_amount"],
        "ledger_balance": computed["ledger_balance"],
        "retention_line": {
            "label": "retention deducted",
            "amount": computed["retention_amount"],
        },
        "release_trigger": trigger,
        "release_amount": round(release, 2),
        "ledger_after_release": round(computed["ledger_balance"] - release, 2),
        "basis": computed["label"],
    }
    return {"ok": True, "result": result, **label(FORMULAS)}
