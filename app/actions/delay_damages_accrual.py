"""Delay damages accrued from the tracked completion date to the cap."""

from __future__ import annotations

from app import domain
from app.authority import FORMULAS, label
from app.formulas import delay_damages


AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "delay_damages_accrual"
BLOCK_IDS: list[str] = []

PERIODS = ["day", "week"]


def handle(payload: dict) -> dict:
    data = dict(payload or {})
    period = domain.text(data.get("rate_period"), "day")
    if period not in PERIODS:
        return domain.refusal(
            "rate_period", "not_allowed", "rate_period must be day or week", PERIODS,
        )

    completion = domain.parse_date(data.get("completion_date"))
    revised = domain.parse_date(data.get("revised_completion_date"))
    as_of = domain.parse_date(data.get("as_of_date")) or domain.today()
    effective = revised or completion

    days_late = 0
    if effective is not None and as_of > effective:
        days_late = (as_of - effective).days

    rate = domain.number(data.get("delay_damages_rate"))
    cap = domain.number(data.get("delay_damages_cap"))
    period_days = domain.number(data.get("days_in_period"), 7.0 if period == "week" else 1.0)
    if period_days <= 0:
        period_days = 1.0
    daily_rate = rate / period_days
    accrued = delay_damages(daily_rate, days_late, cap)

    trail = (
        "%s day(s) late from %s to %s x rate %s per %s%s"
        % (
            days_late,
            effective.isoformat() if effective else "unknown completion date",
            as_of.isoformat(),
            rate,
            period,
            " (capped at %s)" % cap if cap > 0 else "",
        )
    )
    if revised is not None:
        trail += "; extension of time recorded, accrual measured from %s" % revised.isoformat()

    result = {
        "completion_date": completion.isoformat() if completion else None,
        "revised_completion_date": revised.isoformat() if revised else None,
        "effective_completion_date": effective.isoformat() if effective else None,
        "as_of_date": as_of.isoformat(),
        "days_late": days_late,
        "delay_damages_rate": rate,
        "rate_period": period,
        "delay_damages_cap": cap,
        "accrued_amount": accrued["accrued_amount"],
        "capped": accrued["capped"],
        "calculation_trail": trail,
        "basis": accrued["label"],
    }
    return {"ok": True, "result": result, **label(FORMULAS)}
