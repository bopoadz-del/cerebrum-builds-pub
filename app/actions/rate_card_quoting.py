"""Per-class rate card and AUD quotes with GST-exclusive/inclusive display."""

from __future__ import annotations

from typing import Any, Dict

from app import formulas, money_settings
from app.actions._support import refusal, success

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "rate_card_quoting"
ENTITY = "rate_card_quoting"
BLOCK_IDS = []
BLOCK_DEFAULT_ACTIONS = {}


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})
    mode = data.get("display_mode") or "exclusive"
    daily = float(data.get("daily_rate") or 0.0)
    weekly = float(data.get("weekly_rate") or 0.0)
    minimum = int(float(data.get("minimum_hire_days") or 1))
    net = float(data.get("total_incl_gst") or 0.0)
    label = "gst-exclusive"
    gst = data.get("gst_amount")
    total = net
    if mode == "inclusive":
        try:
            totals = formulas.quote_totals(net, inclusive=True)
        except money_settings.MoneySettingMissing as exc:
            return refusal(CAPABILITY_ID, str(exc), field="display_mode",
                           reason="missing_setting")
        gst, total, label = totals["gst"], totals["total"], totals["label"]
    elif daily or weekly:
        published = max(daily, weekly)
        label = "gst-exclusive" if mode == "exclusive" else label
        total = published if total == 0 else total
    if data.get("machine_class") and minimum < 1:
        return refusal(CAPABILITY_ID, "minimum_hire_days must be at least 1",
                       field="minimum_hire_days", reason="invalid_range")
    return success(
        CAPABILITY_ID, data,
        display_mode=mode,
        gst_amount=gst,
        total_incl_gst=total,
        quote_label=label,
        effective_daily=daily or None,
    )
