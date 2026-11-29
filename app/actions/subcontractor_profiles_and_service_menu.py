"""Subcontractor profile and service menu capability.

A subcontractor registers an open-catalogue business profile (there is no
trade whitelist: any trade string is accepted) together with a service menu
item carrying its own name, description, duration, requirements and an AUD
price held as exact decimal money.

The catalogue identity half of the work is the bound ``vendor_catalog`` block
(``register_vendor``). The menu half is computed here: the block keeps the
catalogue identity, this module keeps the priced-to-the-cent service menu the
customer actually buys.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List

from app import formulas, money
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "subcontractor_profiles_and_service_menu"
ENTITY = "subcontractor_profiles_and_service_menu"

BLOCK_IDS = ["vendor_catalog"]
BLOCK_DEFAULT_ACTIONS = {"vendor_catalog": "register_vendor"}

#: The catalogue is open: these are *categories* the block accepts, never a
#: whitelist of the trades a subcontractor may declare.
CATALOGUE_CATEGORIES = ["other"]
CATALOGUE_SCOPE = "open"

DEFAULT_BUSINESS_NAME = "Contractor"
DEFAULT_TRADE = "general"
DEFAULT_SERVICE_NAME = "General service"
DEFAULT_SERVICE_DESCRIPTION = "Standard on-site service visit."
DEFAULT_REQUIREMENTS = "No special requirements declared."
DEFAULT_DURATION_MINUTES = Decimal("60")
DEFAULT_REFERENCE = "record"
DEFAULT_STATUS = "open"


# --------------------------------------------------------------------- helpers
def _text(value: Any, default: str = "") -> str:
    if value is None:
        return default
    text = str(value).strip()
    return text or default


def _decimal(value: Any, field: str) -> Decimal:
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(0 if value is None or value == "" else value))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError("%s: must be a number, got %r" % (field, value))


def _split_list(value: Any) -> List[str]:
    """A service-area list from a list or a comma/semicolon/pipe string."""
    if value is None:
        return []
    items = [str(item) for item in value] if isinstance(value, (list, tuple, set)) else [str(value)]
    out: List[str] = []
    seen = set()
    for chunk in items:
        for piece in chunk.replace("\n", ",").replace(";", ",").replace("|", ",").split(","):
            label = piece.strip()
            if not label:
                continue
            key = label.casefold()
            if key in seen:
                continue
            seen.add(key)
            out.append(label)
    return out


def _call(block_id: str, payload: Dict[str, Any], action: str) -> Dict[str, Any]:
    """Run one bound block. A refusal or a raise is returned, never absorbed."""
    try:
        result = execute(block_id, payload, action=action)
    except Exception as exc:  # noqa: BLE001 - a block refusal is data
        detail = str(exc).strip() or type(exc).__name__
        return {"failed": True, "error": "%s: %s" % (block_id, detail[:300])}
    if not isinstance(result, dict):
        return {"failed": True, "error": "%s: block returned no result" % block_id}
    if result.get("ok") is False:
        return {"failed": True, "error": "%s: %s" % (block_id, _text(result.get("error"), "refused"))}
    if str(result.get("status") or "").lower() == "error":
        return {"failed": True, "error": "%s: %s" % (block_id, _text(result.get("error"), "error status"))}
    return {"failed": False, "result": result}


# --------------------------------------------------------------------- handler
def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})

    reference = _text(data.get("reference"), DEFAULT_REFERENCE)
    status = _text(data.get("status"), DEFAULT_STATUS)

    business_name = _text(data.get("business_name"), DEFAULT_BUSINESS_NAME)
    trade = _text(data.get("trade"), DEFAULT_TRADE)
    service_name = _text(data.get("service_name"), DEFAULT_SERVICE_NAME)
    service_description = _text(
        data.get("service_description") or data.get("description"),
        DEFAULT_SERVICE_DESCRIPTION,
    )
    requirements = _text(data.get("requirements"), DEFAULT_REQUIREMENTS)

    # ---- money and quantity ------------------------------------------------
    try:
        raw_price = _decimal(data.get("price_aud"), "price_aud")
        raw_duration = _decimal(data.get("duration_minutes"), "duration_minutes")
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}

    if raw_price < 0:
        return {
            "ok": False,
            "error": "price_aud: must not be negative, got %s for %s"
            % (money.quantize(raw_price), service_name),
        }

    price = money.quantize(raw_price)
    currency = money.currency()
    duration = money.quantize(raw_duration if raw_duration > 0 else DEFAULT_DURATION_MINUTES)

    # The menu line total is computed by the declared price-line formula, so the
    # UI receives the number together with the provenance that produced it.
    try:
        price_result = formulas.evaluate(
            "price_line",
            {
                "unit_price": str(price),
                "quantity": "1",
                "currency": currency,
            },
        )
    except Exception as exc:  # noqa: BLE001 -- a formula refusal is data
        return {"ok": False, "error": "price_line: %s" % (str(exc)[:300],)}
    price_provenance = formulas.provenance(price_result)
    line_total = price_result["outputs"]["line_total"]

    # ---- service areas -----------------------------------------------------
    service_areas = _split_list(data.get("active_suburbs") or data.get("service_areas"))
    vendor_id = _text(data.get("vendor_id") or data.get("contractor_id"), reference)

    # ---- bound block: the catalogue identity -------------------------------
    block = _call(
        "vendor_catalog",
        {
            "vendor_id": vendor_id,
            "name": business_name,
            "categories": list(CATALOGUE_CATEGORIES),
            "service_areas": list(service_areas),
            "service_name": service_name,
            "description": service_description,
            "price": str(price),
        },
        "register_vendor",
    )
    if block["failed"]:
        return {"ok": False, "error": block["error"]}
    catalogue = block["result"]

    registered_vendor = _text(catalogue.get("vendor_id"), vendor_id)

    # ---- the priced service menu -------------------------------------------
    menu_item = {
        "menu_item_id": "%s:service_menu:1" % reference,
        "vendor_id": registered_vendor,
        "name": service_name,
        "description": service_description,
        "duration_minutes": float(duration),
        "price": str(price),
        "line_total_aud": line_total,
        "currency": currency,
        "requirements": requirements,
        "service_areas": list(service_areas),
        "active": status != "closed",
    }
    service_menu = [menu_item]

    record = {
        "reference": reference,
        "status": status,
        "business_name": business_name,
        "trade": trade,
        "service_name": service_name,
        "service_description": service_description,
        "duration_minutes": float(duration),
        "price_aud": float(price),
        "requirements": requirements,
        "active_suburbs": ", ".join(service_areas),
        # ---- computed domain fields ----
        "vendor_id": registered_vendor,
        "currency": currency,
        "price_exact": str(price),
        "price_line_total_aud": line_total,
        "duration_exact": str(duration),
        "formula": price_provenance,
        "catalogue_scope": CATALOGUE_SCOPE,
        "catalogue_categories": list(CATALOGUE_CATEGORIES),
        "trade_is_whitelisted": False,
        "service_areas": list(service_areas),
        "service_area_count": len(service_areas),
        "service_menu": service_menu,
        "service_menu_count": len(service_menu),
        "catalogue": {
            "block": "vendor_catalog",
            "action": BLOCK_DEFAULT_ACTIONS["vendor_catalog"],
            "vendor_id": registered_vendor,
            "name": _text(catalogue.get("name"), business_name),
            "categories": list(catalogue.get("categories") or CATALOGUE_CATEGORIES),
            "status": _text(catalogue.get("status"), "success"),
            "catalogue_scope": CATALOGUE_SCOPE,
        },
    }
    return {
        "ok": True,
        "record": record,
        "formula": price_provenance,
        "result": {"service_menu": service_menu, "formula": price_provenance},
    }
