"""Contractor roster: the network of contractors a booking can be tied to.

SCOPE
  READS  the request payload
  WRITES the response only (the route persists it for the caller's tenant)
  NEVER  a fabricated contractor id, a roster row without a name
"""

from __future__ import annotations

import re
from typing import Any, Dict, Optional

from app.dispatch import execute, ok, refusal

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "contractor_roster"
ENTITY = "contractor_roster"
BLOCK_IDS = ["vendor_catalog"]

# The vendor catalog declares a closed category set; a carpet-cleaning
# contractor is registered under its generic service category.
ROSTER_CATEGORY = "other"


def _vendor_id(data: Dict[str, Any]) -> str:
    raw = str(data.get("contractor_id") or data.get("full_name") or "contractor").strip().lower()
    slug = re.sub(r"[^a-z0-9]+", "-", raw).strip("-")
    return slug or "contractor"


def handle(payload: Optional[Dict[str, Any]] = None, repo: Any = None) -> Dict[str, Any]:
    data = dict(payload or {})
    name = str(data.get("full_name") or "").strip()
    if not name:
        return {"ok": True, "record": {"full_name": None, "phone": data.get("phone"),
                                       "email": data.get("email"),
                                       "service_area": data.get("service_area"),
                                       "capacity": data.get("capacity"),
                                       "active": data.get("active"),
                                       "specialties": data.get("specialties")},
                "awaiting_input": True, "vendor_id": None}
    vendor_id = _vendor_id(data)
    registered = execute(
        "vendor_catalog",
        {
            "vendor_id": vendor_id,
            "name": name,
            "categories": [ROSTER_CATEGORY],
            "service_radius_km": data.get("service_radius_km") or 1,
            "phone": data.get("phone"),
            "email": data.get("email"),
        },
        action="register_vendor",
    )
    if not ok(registered):
        return {"ok": False, "error": refusal(registered), "block": "vendor_catalog"}
    record = {
        "full_name": name,
        "phone": data.get("phone"),
        "email": data.get("email"),
        "service_area": data.get("service_area"),
        "capacity": data.get("capacity"),
        "active": data.get("active"),
        "specialties": data.get("specialties"),
    }
    return {"ok": True, "record": record, "vendor_id": vendor_id,
            "catalog": registered}
