"""Retention ledger -- running withheld/released balance per contract.

SCOPE
READS:  caller input; the configured retention terms; the prior ledger
        balance the route supplies for this contract.
WRITES: caller output only (the HTTP route persists the ledger entry).
NEVER:  store writes from the handler, hardcoded percentages.
"""

from __future__ import annotations

from app import money_settings, rates
from app.actions._support import boolean, number, ok, refuse, settings_of, text
from app.formulas import KERNEL_RETENTION_LABEL, money, retention_withheld

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "retention_ledger"
ENTITY = "retention_ledger"
BLOCK_IDS = []


def handle(payload):
    payload = dict(payload or {})
    action = text(payload.get("ledger_action") or "calculate")
    if action not in ("calculate", "release"):
        return refuse("unknown ledger action: %s" % action)

    settings = settings_of(payload)
    certified = number(payload.get("certified_amount"))
    supplied_rate = settings.get(
        "retention_percentage", payload.get("retention_percentage")
    )
    try:
        # The percentage is a customer-owned rate: declare it under its
        # stable name so money is only ever scaled by a value the accessor
        # resolves, never by a bare number travelling through the call.
        fraction = rates.declare(rates.RETENTION_PERCENTAGE, supplied_rate)
    except ValueError as exc:
        return refuse(str(exc))
    cap = settings.get("retention_cap", payload.get("retention_cap"))
    prior = number(payload.get("previous_balance"))
    trigger = text(
        payload.get("release_trigger")
        or settings.get("retention_release_trigger")
        or "on_issue"
    )

    withheld = retention_withheld(certified, rates.RETENTION_PERCENTAGE, cap, prior)
    withheld_amount = withheld["retention_withheld"]
    balance_before = withheld["retention_balance"]

    released = 0.0
    if action == "release":
        if trigger == "final_release":
            released = balance_before
        elif trigger == "half_release":
            half_fraction = settings.get(
                "retention_half_release_fraction",
                payload.get("retention_half_release_fraction"),
            )
            try:
                rates.declare(rates.RETENTION_HALF_RELEASE_FRACTION, half_fraction)
            except ValueError as exc:
                return refuse(str(exc))
            released = money(
                balance_before
                * money_settings.rate('retention_half_release_fraction')
            )
        else:
            released = 0.0
    balance = money(balance_before - released)

    record = {
        "id": payload.get("id"),
        "contract_reference": text(payload.get("contract_reference")),
        "certificate_reference": text(payload.get("certificate_reference")),
        "certified_amount": money(certified),
        "retention_percentage": fraction,
        "retention_withheld": withheld_amount,
        "retention_released": released,
        "retention_balance": balance,
        "previous_balance": money(prior),
        "retention_cap": money(cap),
        "release_trigger": trigger,
        "cap_applied": boolean(withheld["cap_applied"]),
        "ledger_action": action,
        "authority_label": KERNEL_RETENTION_LABEL,
    }
    return ok(record)
