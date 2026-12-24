"""task_listing adapter for Handy's four trade categories and Dubai coordinates.

Adapters the block's fail-closed validation and filtering operations: trade
category must be one of Handy's four, the location must be inside Dubai, the
preferred date must not be before today (from config.local_today) and the
budget must be a valid positive AED amount.  Product persistence stays in
app/jobs.py; the block's embedded price bands are not used.
"""

from __future__ import annotations

import math

from .. import config, money
from ..models import (
    TRADE_CATEGORIES,
    require_bool,
    require_date,
    require_fixed,
    require_text,
    unprocessable,
)

# Dubai emirate bounding box (mainland, coastal Dubai and Hatta).
DUBAI_LAT_MIN = 24.5
DUBAI_LAT_MAX = 25.8
DUBAI_LON_MIN = 54.8
DUBAI_LON_MAX = 56.2


def _number(value, field: str) -> float:
    if value is None or isinstance(value, bool):
        raise unprocessable(field, "must be a number")
    if isinstance(value, str):
        try:
            value = float(value.strip())
        except ValueError:
            raise unprocessable(field, "must be a number")
    if not isinstance(value, (int, float)):
        raise unprocessable(field, "must be a number")
    number = float(value)
    if not math.isfinite(number):
        raise unprocessable(field, "must be a finite number")
    return number


def validate_latitude(value) -> float:
    lat = _number(value, "latitude")
    if not (DUBAI_LAT_MIN <= lat <= DUBAI_LAT_MAX):
        raise unprocessable("latitude", f"must be inside Dubai (between {DUBAI_LAT_MIN} and {DUBAI_LAT_MAX})")
    return lat


def validate_longitude(value) -> float:
    lon = _number(value, "longitude")
    if not (DUBAI_LON_MIN <= lon <= DUBAI_LON_MAX):
        raise unprocessable("longitude", f"must be inside Dubai (between {DUBAI_LON_MIN} and {DUBAI_LON_MAX})")
    return lon


def validate_job(data: dict, existing: dict | None = None) -> dict:
    """Fail-closed validation of a job create payload or an edit merged with the stored job."""
    merged = {}
    if existing is not None:
        for key in ("trade_category", "description", "location_text", "latitude", "longitude",
                    "preferred_date", "budget_aed", "currency", "tax_inclusive"):
            merged[key] = existing[key]
        merged["tax_inclusive"] = bool(existing["tax_inclusive"])
    merged.update({k: v for k, v in data.items() if v is not None})

    if "trade_category" not in merged:
        raise unprocessable("trade_category", "field is required")
    trade = require_fixed(merged.get("trade_category"), "trade_category", TRADE_CATEGORIES)
    if "description" not in merged:
        raise unprocessable("description", "field is required")
    description = require_text(merged, "description")
    if "location_text" not in merged:
        raise unprocessable("location_text", "field is required")
    location_text = require_text(merged, "location_text", max_len=500)
    if "latitude" not in merged:
        raise unprocessable("latitude", "field is required")
    latitude = validate_latitude(merged.get("latitude"))
    if "longitude" not in merged:
        raise unprocessable("longitude", "field is required")
    longitude = validate_longitude(merged.get("longitude"))
    if "preferred_date" not in merged:
        raise unprocessable("preferred_date", "field is required")
    preferred_date = require_date(merged.get("preferred_date"), "preferred_date",
                                  not_before=config.local_today())
    if "budget_aed" not in merged:
        raise unprocessable("budget_aed", "field is required")
    try:
        budget = money.parse_money(merged.get("budget_aed"), "budget_aed", positive=True)
    except money.MoneyError as exc:
        raise unprocessable(exc.field, exc.reason)
    if "currency" not in merged:
        raise unprocessable("currency", "field is required")
    try:
        currency = money.validate_currency(merged.get("currency"), "currency")
    except money.MoneyError as exc:
        raise unprocessable(exc.field, exc.reason)
    tax_inclusive = require_bool(data.get("tax_inclusive") if data.get("tax_inclusive") is not None
                                 else merged.get("tax_inclusive"), "tax_inclusive", default=False)
    return {
        "trade_category": trade,
        "description": description,
        "location_text": location_text,
        "latitude": latitude,
        "longitude": longitude,
        "preferred_date": preferred_date,
        "budget_aed": f"{budget:.2f}",
        "currency": currency,
        "tax_inclusive": bool(tax_inclusive),
    }


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlambda / 2) ** 2
    return 2 * radius * math.asin(min(1.0, math.sqrt(a)))


def filter_jobs(rows, *, status=None, trade_category=None, max_budget=None, keyword=None) -> list:
    out = []
    keyword_l = keyword.strip().lower() if keyword else None
    for row in rows:
        if status and row["status"] != status:
            continue
        if trade_category and row["trade_category"] != trade_category:
            continue
        if max_budget is not None and money.to_decimal(row["budget_aed"]) > max_budget:
            continue
        if keyword_l:
            haystack = f"{row['description']} {row['location_text']} {row['trade_category']}".lower()
            if keyword_l not in haystack:
                continue
        out.append(row)
    return out


def run(operation: str, **kwargs):
    """Block-shaped entry point: validate, create, filter_search, distance_match."""
    if operation == "validate":
        return {"valid": True, "normalized": validate_job(kwargs.get("input") or {})}
    if operation == "create":
        return {"valid": True, "normalized": validate_job(kwargs.get("input") or {})}
    if operation == "filter_search":
        return {"rows": filter_jobs(kwargs.get("rows") or [], **kwargs.get("filters", {}))}
    if operation == "distance_match":
        km = distance_km(kwargs["lat1"], kwargs["lon1"], kwargs["lat2"], kwargs["lon2"])
        return {"distance_km": km, "within": km <= kwargs.get("max_km", 50.0)}
    raise ValueError(f"unknown task_listing operation: {operation}")
