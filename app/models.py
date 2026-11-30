"""Capability model specs for the Construction Machine Hire platform.

Every capability is an entity: FIELDS is what the product accepts and
what the store persists. CONSTRAINTS declares the vocabularies and
bounds the handlers enforce, so a payload built from the spec is one the
route accepts.
"""

from __future__ import annotations

import datetime as _dt
from typing import Any, Dict, List


STATUS_VALUES = ["open", "in_progress", "closed"]


def _f(name, ftype="str", required=False, allowed=None, fmt=None, minimum=None, maximum=None):
    spec = {"name": name, "type": ftype}
    if required:
        spec["required"] = True
    if allowed:
        spec["allowed_values"] = list(allowed)
    if fmt:
        spec["format"] = fmt
    if minimum is not None:
        spec["min"] = minimum
    if maximum is not None:
        spec["max"] = maximum
    return spec


MACHINE_TYPES = ["excavator", "road_sweeper", "bobcat", "forklift", "plate_compactor", "roller_compactor", "power_generator"]
SIZE_CLASSES = ["3t", "5t", "8t", "10t", "standard"]
MACHINE_STATUS = ["available", "on_hire", "in_workshop", "off_hire", "sold"]

SPECS: Dict[str, List[dict]] = {
    "fleet_asset_register": [
        _f("reference", required=True),
        _f("asset_number"),
        _f("machine_type", allowed=MACHINE_TYPES),
        _f("size_class", allowed=SIZE_CLASSES),
        _f("make"), _f("model"),
        _f("year", "int", minimum=1950, maximum=2100),
        _f("purchase_cost", "money"),
        _f("machine_status", allowed=MACHINE_STATUS),
        _f("meter_hours", "quantity"),
        _f("service_interval_hours", "quantity"),
        _f("registration_expiry", "date", fmt="date"),
        _f("insurance_expiry", "date", fmt="date"),
        _f("attachments"), _f("location"),
        _f("status", allowed=STATUS_VALUES),
    ],
    "customer_site_records": [
        _f("reference", required=True),
        _f("company_name"), _f("contact_name"),
        _f("email", fmt="email"),
        _f("phone"), _f("abn"),
        _f("site_address"), _f("suburb"),
        _f("delivery_access_notes"),
        _f("status", allowed=STATUS_VALUES),
    ],
    "hire_agreements_booking": [
        _f("reference", required=True),
        _f("machine_id"), _f("customer_id"),
        _f("hire_start", "date", fmt="date"),
        _f("hire_end", "date", fmt="date"),
        _f("daily_rate", "money"), _f("weekly_rate", "money"),
        _f("hire_type", allowed=["dry", "wet"]),
        _f("bond_type", allowed=["bonded", "unbonded"]),
        _f("delivery_charge", "money"), _f("pickup_charge", "money"),
        _f("extension_days", "int", minimum=0),
        _f("early_return", "bool"),
        _f("status", allowed=STATUS_VALUES),
    ],
    "rate_card_quoting": [
        _f("reference", required=True),
        _f("machine_class", allowed=MACHINE_TYPES),
        _f("daily_rate", "money"), _f("weekly_rate", "money"),
        _f("minimum_hire_days", "quantity", minimum=1),
        _f("hire_type", allowed=["dry", "wet"]),
        _f("display_mode", allowed=["exclusive", "inclusive"]),
        _f("gst_amount", "money"), _f("total_incl_gst", "money"),
        _f("status", allowed=STATUS_VALUES),
    ],
    "hire_invoicing_and_receivables": [
        _f("reference", required=True),
        _f("invoice_number"), _f("customer_id"), _f("hire_id"),
        _f("description"),
        _f("subtotal", "money"), _f("gst_amount", "money"),
        _f("total", "money"), _f("amount_paid", "money"),
        _f("due_date", "date", fmt="date"),
        _f("status", allowed=STATUS_VALUES),
    ],
    "delivery_pickup_scheduling": [
        _f("reference", required=True),
        _f("machine_id"), _f("customer_id"),
        _f("run_date", "date", fmt="date"),
        _f("direction", allowed=["delivery", "pickup"]),
        _f("truck"), _f("driver"), _f("subcontractor"),
        _f("site_address"),
        _f("status", allowed=STATUS_VALUES),
    ],
    "maintenance_servicing": [
        _f("reference", required=True),
        _f("machine_id"),
        _f("service_type", allowed=["service", "repair", "breakdown"]),
        _f("service_date", "date", fmt="date"),
        _f("meter_hours", "quantity"),
        _f("cost", "money"),
        _f("downtime_start", "date", fmt="date"),
        _f("downtime_end", "date", fmt="date"),
        _f("notes"),
        _f("status", allowed=STATUS_VALUES),
    ],
    "condition_damage_reporting": [
        _f("reference", required=True),
        _f("machine_id"), _f("hire_id"), _f("customer_id"),
        _f("inspection_stage", allowed=["pre_hire", "post_hire"]),
        _f("condition_grade", allowed=["good", "fair", "poor"]),
        _f("damage_notes"), _f("photo_refs"),
        _f("damage_charge", "money"),
        _f("status", allowed=STATUS_VALUES),
    ],
    "audit": [
        _f("reference", required=True),
        _f("event_type"), _f("actor"), _f("resource"), _f("detail"),
        _f("status", allowed=STATUS_VALUES),
    ],
    "auth": [
        _f("reference", required=True),
        _f("principal"),
        _f("role", allowed=["admin", "pro", "basic", "readonly"]),
        _f("token_ref"),
        _f("decision", allowed=["allow", "deny"]),
        _f("status", allowed=STATUS_VALUES),
    ],
    "construction": [
        _f("reference", required=True),
        _f("document_type"), _f("concrete_volume_m3", "quantity"),
        _f("steel_weight_kg", "quantity"), _f("floor_area_m2", "quantity"),
        _f("confidence", "float", minimum=0, maximum=1), _f("summary"),
        _f("status", allowed=STATUS_VALUES),
    ],
    "dashboard": [
        _f("reference", required=True),
        _f("widget"), _f("layout"), _f("metric"),
        _f("value", "float"),
        _f("status", allowed=STATUS_VALUES),
    ],
    "email": [
        _f("reference", required=True),
        _f("to", fmt="email"), _f("subject"), _f("body"),
        _f("provider"),
        _f("delivery_status", allowed=["queued", "sent", "failed"]),
        _f("status", allowed=STATUS_VALUES),
    ],
    "google_drive": [
        _f("reference", required=True),
        _f("document_name"), _f("folder"), _f("file_id"), _f("mime_type"),
        _f("content_hash"),
        _f("status", allowed=STATUS_VALUES),
    ],
    "insurance": [
        _f("reference", required=True),
        _f("policy_number"), _f("cover_type"),
        _f("loss_ratio", "quantity"), _f("combined_ratio", "quantity"),
        _f("confidence", "float", minimum=0, maximum=1), _f("summary"),
        _f("status", allowed=STATUS_VALUES),
    ],
    "search": [
        _f("reference", required=True),
        _f("query"), _f("result_count", "int", minimum=0), _f("top_result"),
        _f("status", allowed=STATUS_VALUES),
    ],
    "voice": [
        _f("reference", required=True),
        _f("operation", allowed=["tts", "stt", "languages"]),
        _f("language"), _f("transcript"), _f("audio_ref"),
        _f("status", allowed=STATUS_VALUES),
    ],
}

CAPABILITIES = list(SPECS)

_PY_TYPES = {
    "str": str, "int": int, "float": float, "bool": bool,
    "date": _dt.date, "datetime": _dt.datetime, "money": float,
    "quantity": float, "email": str, "time": _dt.time,
}

MONEY_FIELDS = {
    cap: [f["name"] for f in fields if f.get("type") == "money"]
    for cap, fields in SPECS.items()
}
QUANTITY_FIELDS = {
    cap: [f["name"] for f in fields if f.get("type") == "quantity"]
    for cap, fields in SPECS.items()
}


class CapabilityModel:
    ENTITY = ""
    FIELDS: List[str] = []
    CONSTRAINTS: Dict[str, dict] = {}
    MONEY_FIELDS: List[str] = []
    QUANTITY_FIELDS: List[str] = []

    def __init__(self, **values: Any):
        self.id = values.pop("id", None)
        for name in self.FIELDS:
            setattr(self, name, values.get(name))

    @classmethod
    def from_dict(cls, data: Dict[str, Any]):
        return cls(**dict(data or {}))

    def to_dict(self) -> Dict[str, Any]:
        out = {name: getattr(self, name, None) for name in self.FIELDS}
        out["id"] = self.id
        return out


def _build(capability: str, fields: List[dict]):
    constraints: Dict[str, dict] = {}
    annotations: Dict[str, Any] = {"id": Any}
    for field in fields:
        name = field["name"]
        rule = {k: v for k, v in field.items() if k != "name"}
        constraints[name] = rule
        annotations[name] = _PY_TYPES.get(field.get("type", "str"), str)
    attrs = {
        "ENTITY": capability,
        "FIELDS": [f["name"] for f in fields],
        "CONSTRAINTS": constraints,
        "MONEY_FIELDS": [f["name"] for f in fields if f.get("type") == "money"],
        "QUANTITY_FIELDS": [f["name"] for f in fields if f.get("type") == "quantity"],
        "__annotations__": annotations,
        "__doc__": capability.replace("_", " ").title() + " entity.",
    }
    return type("".join(part.title() for part in capability.split("_")), (CapabilityModel,), attrs)


MODELS = {cap: _build(cap, fields) for cap, fields in SPECS.items()}
