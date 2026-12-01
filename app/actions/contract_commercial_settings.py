"""The single source of the contract's commercial figures."""

from __future__ import annotations

from app import domain, money_settings
from app.authority import CERTIFIED, label


AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "contract_commercial_settings"
BLOCK_IDS: list[str] = []

PERIODS = ["day", "week"]


def handle(payload: dict) -> dict:
    data = dict(payload or {})
    period = domain.text(data.get("delay_damages_period"), "day")
    if period not in PERIODS:
        return domain.refusal(
            "delay_damages_period", "not_allowed",
            "delay_damages_period must be day or week", PERIODS,
        )

    completion = domain.parse_date(data.get("contractual_completion_date"))
    result = {
        "contract_sum": domain.number(data.get("contract_sum")),
        "currency": money_settings.currency(),
        "country": money_settings.country(),
        "retention_rate": domain.number(data.get("retention_rate")),
        "retention_cap": domain.number(data.get("retention_cap")),
        "retention_release_terms": domain.text(data.get("retention_release_terms")),
        "delay_damages_rate": domain.number(data.get("delay_damages_rate")),
        "delay_damages_period": period,
        "delay_damages_cap": domain.number(data.get("delay_damages_cap")),
        "contractual_completion_date": completion.isoformat() if completion else None,
        "certification_terms": domain.text(data.get("certification_terms")),
        "interest_terms": domain.text(data.get("interest_terms")),
        "assumptions": [],
        "source": "contract_settings",
    }
    return {"ok": True, "result": result, **label(CERTIFIED)}
