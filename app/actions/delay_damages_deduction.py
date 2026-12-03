"""Delay damages deduction, traced to the missed completion date.

SCOPE
READS:  caller input; configured daily rate, cap and grace; the deduction
        already applied on previous certificates (route-supplied context).
WRITES: caller output only (the HTTP route persists the deduction record).
NEVER:  store writes from the handler, assumed rates or caps.
"""

from __future__ import annotations

from app.actions._support import boolean, integer, number, ok, refuse, settings_of, text
from app.formulas import (
    KERNEL_DELAY_LABEL,
    delay_damages,
    delay_damages_amount,
    money,
    parse_date,
)

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "delay_damages_deduction"
ENTITY = "delay_damages_deduction"
BLOCK_IDS = []


def handle(payload):
    payload = dict(payload or {})
    action = text(payload.get("deduction_action") or "calculate")
    if action != "calculate":
        return refuse("unknown deduction action: %s" % action)

    settings = settings_of(payload)
    completion = payload.get("completion_date") or settings.get("completion_date")
    period_end = payload.get("period_end_date")
    rate = number(settings.get("delay_damages_rate", payload.get("delay_damages_rate")))
    cap = number(settings.get("delay_damages_cap", payload.get("delay_damages_cap")))
    already = number(payload.get("previously_deducted"))
    grace = settings.get("delay_damages_grace_days")

    computed = delay_damages(completion, period_end, rate, cap, already, grace)
    days_late = computed["days_late"]
    if not days_late:
        # No usable pair of dates: use the days the caller measured. The
        # deduction still runs through the same configured rate and cap, and
        # the cap bounds the cumulative charge across certificates.
        days_late = max(integer(payload.get("days_late")), 0)
        computed = delay_damages_amount(days_late, rate, cap, already)

    deduction = computed["deduction_amount"]
    damages_due = computed["damages_due"]
    remaining_before = computed["cap_remaining"]
    remaining_after = computed["cap_remaining_after"]
    cap_reached = computed["cap_reached"]

    completion_text = text(completion)
    traced = computed.get("traced_completion_date", "")
    if not traced and completion_text and completion_text != "sample":
        traced = completion_text
    if not traced:
        parsed = parse_date(completion)
        traced = parsed.isoformat() if parsed else ""

    record = {
        "id": payload.get("id"),
        "contract_reference": text(payload.get("contract_reference")),
        "completion_date": completion_text,
        "period_end_date": text(period_end),
        "delay_damages_rate": rate,
        "delay_damages_cap": cap,
        "previously_deducted": already,
        "days_late": int(days_late),
        "deduction_amount": deduction,
        "damages_due": damages_due,
        "incremental_due": computed["incremental_due"],
        "cap_remaining": remaining_before,
        "cap_remaining_after": remaining_after,
        "cap_reached": boolean(cap_reached),
        "traced_completion_date": traced,
        "deduction_action": action,
        "authority_label": KERNEL_DELAY_LABEL,
    }
    return ok(record)
