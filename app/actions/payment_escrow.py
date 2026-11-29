"""Payment escrow capability: quote the platform fee for a booking amount.

Distinct behaviour: this handler never trusts the quoted money blindly. It
asks the locked escrow block for a fee quote, then *recomputes* the split from
the operator-declared commission rate through ``app.money.commission_split``
and stores both sides plus a reconciliation verdict, so a drifted quote is
visible in the record instead of being averaged away.
"""

from __future__ import annotations

from typing import Any, Dict

from app import money
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "payment_escrow"
ENTITY = "payment_escrow"
BLOCK_IDS = ["payment_escrow"]
BLOCK_DEFAULT_ACTIONS = {"payment_escrow": "fee_quote"}

_BLOCK = BLOCK_IDS[0]


def _refusal(reason: Any) -> Dict[str, Any]:
    text = str(reason or "block refused").strip() or "block refused"
    return {"ok": False, "error": "%s: %s" % (_BLOCK, text[:300])}


def _block_error(result: Any) -> str:
    if not isinstance(result, dict):
        return "block returned no result"
    if result.get("ok") is False:
        return str(result.get("error") or "block refused")
    status = str(result.get("status") or "").lower()
    if status in ("error", "failed", "failure"):
        return str(result.get("error") or result.get("detail") or "status " + status)
    if not status and result.get("error"):
        return str(result.get("error"))
    return ""


def _as_decimal(value: Any):
    if value in (None, ""):
        return None
    try:
        return money.quantize(value)
    except Exception:  # noqa: BLE001 -- an unparseable quote is simply not compared
        return None


def handle(payload: dict) -> dict:
    data = dict(payload or {})
    reference = str(data.get("reference") or "record")
    amount = data.get("amount_aud")
    amount_supplied = amount not in (None, "")
    amount_problem = None
    if amount_supplied:
        try:
            amount = money.quantize(amount)
        except Exception:  # noqa: BLE001 -- an unpriceable amount is not quoted
            amount_problem = "amount_aud %r is not a priceable amount" % (amount,)
            amount_supplied = False
    if not amount_supplied:
        amount = 0

    try:
        split = money.commission_split(amount)
        currency = money.currency()
        commission_rate = str(money.rate("platform_commission"))
    except Exception as exc:  # noqa: BLE001 -- a missing declared rate is a refusal, not a 500
        return _refusal(exc)

    if not amount_supplied:
        # No amount was given, so there is no quote to ask the block for.
        return {
            "ok": True,
            "record": {
                "reference": reference,
                "status": str(data.get("status") or "open"),
                "payment_id": str(data.get("payment_id") or reference),
                "booking_id": str(data.get("booking_id") or ""),
                "operation": "fee_quote",
                "currency": split["currency"],
                "amount_aud": split["amount_aud"],
                "platform_commission_aud": split["platform_commission_aud"],
                "contractor_payout_aud": split["contractor_payout_aud"],
                "commission_rate": split["commission_rate"],
                "reconciliation": "not_quoted",
                "quote_error": amount_problem,
            },
        }

    try:
        result = execute(
            _BLOCK,
            {
                "operation": "fee_quote",
                "amount": amount,
                "currency": currency,
                "platform_fee_rate": commission_rate,
            },
            action=BLOCK_DEFAULT_ACTIONS[_BLOCK],
        )
    except Exception as exc:  # noqa: BLE001
        return _refusal(exc)

    problem = _block_error(result)
    if problem:
        return _refusal(problem)

    quoted_fee = _as_decimal(result.get("platform_fee"))
    expected_fee = _as_decimal(split["platform_commission_aud"])
    if quoted_fee is None or expected_fee is None:
        reconciliation = "uncompared"
    elif quoted_fee == expected_fee:
        reconciliation = "matched"
    else:
        reconciliation = "mismatch"

    record = {
        "reference": reference,
        "status": str(data.get("status") or "open"),
        "payment_id": str(data.get("payment_id") or reference),
        "booking_id": str(data.get("booking_id") or ""),
        "operation": "fee_quote",
        "currency": str(result.get("currency") or currency),
        "amount_aud": split["amount_aud"],
        "platform_commission_aud": split["platform_commission_aud"],
        "contractor_payout_aud": split["contractor_payout_aud"],
        "commission_rate": split["commission_rate"],
        "quoted_platform_fee": str(result.get("platform_fee") or ""),
        "quoted_provider_net": str(result.get("provider_net") or ""),
        "reconciliation": reconciliation,
    }
    return {"ok": True, "record": record}
