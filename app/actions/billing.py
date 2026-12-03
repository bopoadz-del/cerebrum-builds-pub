"""Billing capability (reused billing block, platform certificate ledger).

SCOPE
READS:  caller input; the certificate ledger the route resolves for the
        certificate's contract; the billing block's usage contract.
WRITES: caller output only (the HTTP route persists the billing record).
NEVER:  store writes from the handler, external accounting egress, a
        currency typed into code.

The record is the platform's own AED certificate-billing figure: the amount
is the certified net for the certificate (or the contract total the route
supplies), the currency is the declared platform currency read at run time,
and the certificate count is measured from the ledger. The reused billing
block meters platform usage; there is no Xero/QuickBooks/SAP/Excel call.
"""

from __future__ import annotations

from app import money_settings
from app.actions._support import block_failed, integer, number, ok, refuse, text
from app.block_inputs import BLOCK_DEFAULT_ACTIONS
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "billing"
ENTITY = "billing"
BLOCK_IDS = ["billing"]
BLOCK_DEFAULT_ACTIONS = {"billing": BLOCK_DEFAULT_ACTIONS.get("billing")}

LEDGER_LABEL = "layer 3: formulas (platform certificate ledger)"


def handle(payload):
    payload = dict(payload or {})
    action = text(payload.get("billing_action") or "record_usage")
    if action not in ("record_usage", "check_quota"):
        return refuse("unknown billing action: %s" % action)

    currency = money_settings.currency()

    certificates = integer(payload.get("certificates_billed"))
    certified_total = number(payload.get("certified_total"))
    amount = number(payload.get("amount"))
    if amount <= 0:
        amount = certified_total
    units = integer(payload.get("usage_units")) or certificates

    block_input = {
        "api_key": text(payload.get("customer_reference") or "platform-account"),
        "block": "construction",
        "tokens": units,
        "amount": amount,
    }
    result = execute(
        "billing",
        block_input,
        action=action,
        params={"action": action},
    )
    failure = block_failed(result)
    if failure:
        return refuse("billing block refused: %s" % failure)

    answer = result.get("result") if isinstance(result, dict) else {}
    remaining = 0.0
    if isinstance(answer, dict):
        remaining = number(answer.get("remaining"))
    record = {
        "id": payload.get("id"),
        "certificate_reference": text(payload.get("certificate_reference")),
        "amount": amount,
        "currency": currency,
        "certificates_billed": certificates,
        "usage_units": units,
        "customer_reference": text(payload.get("customer_reference")),
        "billing_action": action,
        "quota_remaining": remaining,
        "authority_label": LEDGER_LABEL,
    }
    return ok(record)
