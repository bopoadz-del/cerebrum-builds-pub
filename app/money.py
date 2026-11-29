"""Money arithmetic for the platform.

Rates the customer owns are settings, never literals: the deploy environment
wins (PLATFORM_RATE_<NAME>), then the declared product settings file.
"""

from __future__ import annotations

import json
import os
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any, Dict

from app import money_settings

CENT = Decimal("0.01")
ROOT = Path(__file__).resolve().parents[1]
SETTINGS_FILE = ROOT / "docs" / "money_settings.json"


class MoneyError(ValueError):
    """A money path cannot run without its declared setting."""


def declared_settings() -> Dict[str, Any]:
    try:
        return json.loads(SETTINGS_FILE.read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        return {}


def rate(name: str) -> Decimal:
    """An operator-owned rate: env first, then the declared settings file.

    A *present but malformed* environment value is refused, naming its
    variable; only a genuinely absent setting falls back to the declared
    product file. Swallowing a bad ``PLATFORM_RATE_*`` would silently run
    the ledger at a rate the operator did not set.
    """
    key = str(name or "").strip().lower()
    try:
        return Decimal(str(money_settings.rate(key)))
    except money_settings.MoneySettingMissing:
        pass
    except (ValueError, TypeError, ArithmeticError) as exc:
        env = "PLATFORM_RATE_" + key.upper()
        raise MoneyError(
            "%s is set but is not a number: %r" % (env, os.getenv(env))
        ) from exc
    declared = (declared_settings().get("rates") or {}).get(key)
    if declared in (None, ""):
        raise MoneyError("no %s rate declared (PLATFORM_RATE_%s)" % (key, key.upper()))
    return Decimal(str(declared))


def currency() -> str:
    return money_settings.currency()


def quantize(value: Any) -> Decimal:
    return Decimal(str(value if value not in (None, "") else 0)).quantize(CENT, rounding=ROUND_HALF_UP)


def commission_split(amount: Any) -> Dict[str, Any]:
    total = quantize(amount)
    commission_rate = rate("platform_commission")
    if commission_rate < 0 or commission_rate > 1:
        raise MoneyError(
            "platform_commission must be a fraction between 0 and 1 "
            "(PLATFORM_RATE_PLATFORM_COMMISSION), got %s" % commission_rate
        )
    commission = (total * commission_rate).quantize(CENT, rounding=ROUND_HALF_UP)
    payout = (total - commission).quantize(CENT, rounding=ROUND_HALF_UP)
    return {
        "amount_aud": str(total),
        "platform_commission_aud": str(commission),
        "contractor_payout_aud": str(payout),
        "currency": currency(),
        "commission_rate": str(commission_rate),
    }


def tax_component(amount: Any, treatment: str) -> Dict[str, Any]:
    """GST treatment is configurable; the rate is never assumed."""
    mode = str(treatment or "unset")
    total = quantize(amount)
    if mode == "unset":
        return {"gst_treatment": "unset", "tax_aud": "0.00"}
    try:
        gst = money_settings.tax_rate()
    except Exception:
        return {"gst_treatment": mode, "tax_aud": "0.00", "tax_rate_unset": True}
    rate_value = Decimal(str(gst))
    if mode == "inclusive":
        tax = (total - (total / (Decimal("1") + rate_value))).quantize(CENT, rounding=ROUND_HALF_UP)
    else:
        tax = (total * rate_value).quantize(CENT, rounding=ROUND_HALF_UP)
    return {"gst_treatment": mode, "tax_aud": str(tax)}
