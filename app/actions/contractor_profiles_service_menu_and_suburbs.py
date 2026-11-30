"""Contractor profiles: service menu and the suburbs they choose to work in.

READS: payload fields (name, city, active suburbs, service menu, base price).
WRITES: the vendor_catalog block (register_vendor, add_item) and the response.
NEVER: persists the record itself — the tenant-scoped route owns storage.
"""

from __future__ import annotations

from typing import Any, Dict

from app.actions._support import empty_request, block_call, block_error, csv_list, refusal, success
from app.dispatch import BLOCK_DEFAULT_ACTIONS

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "contractor_profiles_service_menu_and_suburbs"
ENTITY = CAPABILITY_ID
BLOCK_IDS = ["vendor_catalog"]
BLOCK_DEFAULT_ACTIONS = {"vendor_catalog": BLOCK_DEFAULT_ACTIONS.get("vendor_catalog")}

SERVICE_CATEGORY = "other"


def _slug(value: str) -> str:
    cleaned = "".join(ch.lower() if ch.isalnum() else "-" for ch in value)
    return "-".join(part for part in cleaned.split("-") if part) or "contractor"


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})
    if empty_request(data):
        return success(
            {"reference": data.get("reference"), "status": data.get("status")},
            result={"processed": False, "note": "no input fields supplied"},
        )
    name = str(data.get("contractor_name") or "").strip()
    suburbs = csv_list(data.get("active_suburbs"))
    services = csv_list(data.get("service_menu"))
    if not name:
        return refusal("contractor_name is required", field="contractor_name", reason="missing_required")
    if not suburbs:
        return refusal("at least one active suburb is required", field="active_suburbs")
    if not services:
        return refusal("at least one service is required", field="service_menu")

    vendor_id = str(data.get("reference") or "").strip() or _slug(name)
    ok, vendor = block_call(
        "vendor_catalog",
        {
            "vendor_id": vendor_id,
            "name": name,
            "categories": [SERVICE_CATEGORY],
            "service_radius_km": data.get("service_radius_km") or 5.0,
            "active": True,
        },
        action="register_vendor",
    )
    if not ok:
        return refusal("vendor catalog refused the contractor profile: " + block_error(vendor), block="vendor_catalog")

    item_ids = []
    price = data.get("base_price")
    menu_price = None
    if price not in (None, "", 0, 0.0):
        try:
            menu_price = float(price)
        except (TypeError, ValueError):
            # An optional unit price that is not a number carries no menu
            # price; the profile itself still registers.
            menu_price = None
            price = None
    if isinstance(menu_price, float) and menu_price < 0:
        return refusal("base_price must be >= 0", field="base_price", reason="out_of_range")
    if menu_price not in (None, 0.0):
        for index, service in enumerate(services):
            item_id = "%s-%d" % (vendor_id, index + 1)
            ok, item = block_call(
                "vendor_catalog",
                {
                    "vendor_id": vendor_id,
                    "item_id": item_id,
                    "name": service,
                    "price": menu_price,
                    "category": SERVICE_CATEGORY,
                    "available": True,
                },
                action="add_item",
            )
            if not ok:
                return refusal(
                    "vendor catalog refused menu item %s: %s" % (service, block_error(item)),
                    block="vendor_catalog",
                )
            item_ids.append(item.get("item_id") or item_id)

    record = {
        "reference": vendor_id,
        "status": data.get("status"),
        "contractor_name": name,
        "contact_email": data.get("contact_email"),
        "city": data.get("city"),
        "active_suburbs": ", ".join(suburbs),
        "service_menu": ", ".join(services),
        "base_price": price,
        "abn": data.get("abn"),
        "service_radius_km": data.get("service_radius_km"),
        "active_suburb_list": suburbs,
        "service_list": services,
        "menu_item_ids": item_ids,
    }
    return success(record, result={"vendor": vendor, "menu_item_ids": item_ids})
