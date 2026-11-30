"""Money and schedule formulas this product uses.

The platform split is a rate the customer owns: it is read from
app.money_settings.rate('platform_split'), never typed into code. Tax is
the operator's PLATFORM_TAX_RATE. No Store-certified formula is
re-implemented here.

The schedule/menu derivations below are arithmetic on the record's own
declared fields; the kernel and the Store publish no definition for them,
so each is labelled "improvised, no Store coverage" in its result.
"""

from __future__ import annotations

import datetime
from typing import Any, Callable, Dict

from app.money_settings import MoneySettingMissing, rate, tax_rate

AUTHORITY = "formulas"
IMPROVISED = "improvised, no Store coverage"


def platform_split(amount: float) -> Dict[str, Any]:
    split = rate("platform_split")
    fee = amount * split
    return {
        "amount": amount,
        "rate": split,
        "platform_fee": fee,
        "contractor_payout": amount - fee,
        "authority": AUTHORITY,
        "source": "operator rate PLATFORM_RATE_PLATFORM_SPLIT",
    }


def tax_on(amount: float) -> Dict[str, Any]:
    current = tax_rate()
    return {
        "net": amount,
        "rate": current,
        "tax": amount * current,
        "gross": amount + (amount * current),
        "authority": AUTHORITY,
        "source": "operator setting PLATFORM_TAX_RATE",
    }


def _num(value: Any) -> float:
    if isinstance(value, bool) or value is None:
        raise ValueError("a number is required")
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text:
        raise ValueError("a number is required")
    return float(text)


def _items(value: Any) -> list:
    if value in (None, ""):
        return []
    if isinstance(value, (list, tuple, set)):
        return [item for item in value if str(item).strip()]
    return [item for item in str(value).split(",") if item.strip()]


def _menu_item_count(inputs: Dict[str, Any]) -> int:
    # improvised, no Store coverage: count of the record's own menu entries.
    return len(_items(inputs.get("service_menu")))


def _active_suburb_count(inputs: Dict[str, Any]) -> int:
    # improvised, no Store coverage: count of the record's own chosen suburbs.
    return len(_items(inputs.get("active_suburbs")))


def _clock(value: Any) -> datetime.time:
    if isinstance(value, datetime.time):
        return value
    if isinstance(value, datetime.datetime):
        return value.time()
    text = str(value or "").strip()
    for pattern in ("%H:%M:%S", "%H:%M"):
        try:
            return datetime.datetime.strptime(text, pattern).time()
        except ValueError:
            continue
    raise ValueError("a time (HH:MM[:SS]) is required")


def _schedule_window_hours(inputs: Dict[str, Any]) -> float:
    # improvised, no Store coverage: closed interval end - start.
    start = _clock(inputs.get("start_time"))
    end = _clock(inputs.get("end_time"))
    begin = start.hour * 3600 + start.minute * 60 + start.second
    finish = end.hour * 3600 + end.minute * 60 + end.second
    return (finish - begin) / 3600.0


EVALUATORS: Dict[str, Callable[[Dict[str, Any]], Any]] = {
    "menu_item_count": _menu_item_count,
    "active_suburb_count": _active_suburb_count,
    "schedule_window_hours": _schedule_window_hours,
}

SOURCES: Dict[str, str] = {
    "menu_item_count": IMPROVISED,
    "active_suburb_count": IMPROVISED,
    "schedule_window_hours": IMPROVISED,
}


def evaluate(name: str, inputs: Dict[str, Any]) -> Dict[str, Any]:
    """Evaluate one declared derived field, or report why it is uncomputed."""
    evaluator = EVALUATORS.get(str(name or ""))
    if evaluator is None:
        return {
            "formula": name,
            "computed": False,
            "reason": "no formula named %s in app.formulas" % (name,),
        }
    try:
        value = evaluator(dict(inputs or {}))
    except MoneySettingMissing as exc:
        return {"formula": name, "computed": False, "reason": str(exc)}
    except (KeyError, TypeError, ValueError) as exc:
        return {
            "formula": name,
            "computed": False,
            "reason": "%s: %s" % (type(exc).__name__, exc),
        }
    return {
        "formula": name,
        "computed": True,
        "value": value,
        "authority": AUTHORITY,
        "source": SOURCES.get(name, IMPROVISED),
    }
