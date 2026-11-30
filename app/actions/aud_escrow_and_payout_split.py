"""AUD escrow ledger entry with the platform split and sign-off release.

READS: the job amount, customer sign-off, and the platform split rate the
       operator sets (PLATFORM_RATE_PLATFORM_SPLIT); country/currency from
       app.money_settings.
WRITES: the simulated ledger decision (fee, contractor payout, release flag).
NEVER: pretends card acquiring or payout rails are live — the route answers
       the declared placeholder refusal until a merchant account exists.
"""

from __future__ import annotations

from typing import Any, Dict

from app.actions._support import empty_request, refusal, success
from app.dispatch import BLOCK_DEFAULT_ACTIONS
from app.money_settings import MoneySettingMissing, currency, rate

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "aud_escrow_and_payout_split"
ENTITY = CAPABILITY_ID
BLOCK_IDS = []
BLOCK_DEFAULT_ACTIONS = {}

SPLIT_RATE_NAME = "platform_split"


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})
    if empty_request(data):
        return success(
            {"reference": data.get("reference"), "status": data.get("status")},
            result={"processed": False, "note": "no input fields supplied"},
        )
    job_id = str(data.get("job_id") or data.get("reference") or "").strip()
    if not job_id:
        return refusal("job_id is required", field="job_id", reason="missing_required")
    try:
        amount = float(data.get("amount") or 0)
    except (TypeError, ValueError):
        return refusal("amount must be a number", field="amount")
    if amount <= 0:
        return refusal("amount must be positive", field="amount", reason="out_of_range")

    split = None
    try:
        split = rate(SPLIT_RATE_NAME)
    except MoneySettingMissing:
        split = None
    if split is not None:
        if split < 0 or split > 1:
            return refusal("the configured platform split must be between 0 and 1", field="platform_fee")
        platform_fee = amount * split
        contractor_payout = amount - platform_fee
        rate_source = "operator rate PLATFORM_RATE_PLATFORM_SPLIT"
    else:
        # No rate setting: the simulated ledger may journal a fee the caller
        # states, but never invents one and never presents a payout rail.
        try:
            platform_fee = float(data.get("platform_fee"))
        except (TypeError, ValueError):
            return {
                "ok": False,
                "error": "no platform split configured; supply platform_fee or set PLATFORM_RATE_PLATFORM_SPLIT",
                "error_kind": "unavailable",
                "settings": ["PLATFORM_RATE_PLATFORM_SPLIT"],
            }
        if platform_fee < 0 or platform_fee > amount:
            return refusal("platform_fee must be between 0 and amount", field="platform_fee")
        contractor_payout = amount - platform_fee
        rate_source = "caller-supplied platform_fee; PLATFORM_RATE_PLATFORM_SPLIT is not configured"
    signoff = bool(data.get("customer_signoff"))
    released = bool(signoff and contractor_payout > 0)

    record = {
        "reference": data.get("reference"),
        "status": data.get("status"),
        "job_id": job_id,
        "amount": amount,
        "platform_fee": platform_fee,
        "contractor_payout": contractor_payout,
        "customer_signoff": signoff,
        "payout_released": released,
        "currency": currency(),
        "ledger": "simulated",
    }
    return success(
        record,
        result={
            "ledger": "simulated",
            "platform_split_rate": split,
            "rate_source": rate_source,
            "payout_released": released,
            "release_rule": "contractor payout is released only on customer sign-off",
            "placeholder": (
                "card acquiring, escrow and contractor payouts are simulated until a "
                "Stripe-type merchant account is supplied"
            ),
        },
    )
