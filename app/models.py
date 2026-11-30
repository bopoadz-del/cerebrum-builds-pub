"""Capability models: the declared field contract every route and probe reads.

Each model lists FIELDS (the stored columns), CONSTRAINTS (required,
allowed_values, bounds, format) and MONEY_FIELDS / QUANTITY_FIELDS so the
writer contract can see which numbers are money and which are units.
"""

from __future__ import annotations

import dataclasses
import datetime
from typing import Any, Dict, List, Type

ENVELOPE_FIELDS = ("reference", "status")
STATUS_VALUES = ["open", "in_progress", "closed"]


class BaseModel:
    ENTITY = ""
    FIELDS: List[str] = []
    CONSTRAINTS: Dict[str, Dict[str, Any]] = {}
    MONEY_FIELDS = ()
    QUANTITY_FIELDS = ()
    DEFAULTS: Dict[str, Any] = {}
    DERIVED_FIELDS: Dict[str, Dict[str, Any]] = {}

    def __init__(self, **values: Any):
        for name in self.FIELDS:
            setattr(self, name, values.get(name, self.DEFAULTS.get(name)))
        self.id = values.get("id")

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "BaseModel":
        payload = dict(data or {})
        return cls(**{name: payload.get(name) for name in cls.FIELDS if name in payload})

    def to_dict(self) -> Dict[str, Any]:
        out = {name: getattr(self, name, None) for name in self.FIELDS}
        out["id"] = getattr(self, "id", None)
        return out


def _default(py_type: Any) -> Any:
    if py_type is bool:
        return False
    if py_type is int:
        return 0
    if py_type is float:
        return 0.0
    if py_type in (datetime.datetime, datetime.date, datetime.time):
        return None
    return ""


def build_model(
    class_name: str,
    entity: str,
    fields: List[tuple],
) -> Type[BaseModel]:
    annotations: Dict[str, Any] = {}
    constraints: Dict[str, Dict[str, Any]] = {}
    defaults: Dict[str, Any] = {}
    money: List[str] = []
    quantity: List[str] = []
    derived: Dict[str, Dict[str, Any]] = {}
    names: List[str] = []
    for name, py_type, rules, role in fields:
        rules = dict(rules or {})
        if role == "derived":
            derived[name] = rules
            continue
        names.append(name)
        annotations[name] = py_type
        declared_default = rules.pop("default", _default(py_type))
        constraints[name] = rules
        defaults[name] = declared_default
        if role == "money":
            money.append(name)
        elif role == "quantity":
            quantity.append(name)
    dataclass_fields = [
        (name, annotations[name], dataclasses.field(default=defaults[name]))
        for name in names
    ]
    namespace = {
        "__module__": __name__,
        "ENTITY": entity,
        "FIELDS": names,
        "CONSTRAINTS": constraints,
        "DEFAULTS": defaults,
        "MONEY_FIELDS": tuple(money),
        "QUANTITY_FIELDS": tuple(quantity),
        "DERIVED_FIELDS": dict(derived),
    }
    return dataclasses.make_dataclass(
        class_name, dataclass_fields, bases=(BaseModel,), namespace=namespace
    )


def _f(name: str, py_type: Any, role: str = "", **rules: Any):
    return (name, py_type, rules, role)


def _d(name: str, formula: str, args: List[str], py_type: Any = float):
    """A field the spec derives through app.formulas (never stored)."""
    return (name, py_type, {"formula": formula, "args": list(args)}, "derived")


ENVELOPE = [
    _f("reference", str, required=True),
    _f("status", str, required=True, allowed_values=list(STATUS_VALUES)),
]

MODEL_SPECS: Dict[str, tuple] = {}


def _register(capability: str, class_name: str, fields: List[tuple]) -> None:
    MODEL_SPECS[capability] = (class_name, fields)


_register(
    "contractor_profiles_service_menu_and_suburbs",
    "ContractorProfile",
    ENVELOPE + [
        _f("contractor_name", str, required=True),
        _f("contact_email", str, format="email"),
        _f("city", str, required=True, allowed_values=["Gold Coast", "Brisbane"]),
        _f("active_suburbs", str, required=True),
        _f("service_menu", str, required=True),
        _f("base_price", float, "money"),
        _f("abn", str),
        _f("service_radius_km", float, "quantity", min=0.0),
        _d("service_count", "menu_item_count", ["service_menu"], int),
        _d("active_suburb_count", "active_suburb_count", ["active_suburbs"], int),
    ],
)

_register(
    "contractor_availability_and_schedule",
    "ContractorAvailability",
    ENVELOPE + [
        _f("contractor_id", str, required=True),
        _f(
            "weekday",
            str,
            required=True,
            allowed_values=[
                "Monday", "Tuesday", "Wednesday", "Thursday",
                "Friday", "Saturday", "Sunday",
            ],
        ),
        _f("start_time", datetime.time),
        _f("end_time", datetime.time),
        _f("capacity", float, "quantity", min=0.0),
        _f("available", bool),
        _d("window_hours", "schedule_window_hours", ["start_time", "end_time"]),
    ],
)

_register(
    "customer_browse_and_book_by_suburb_and_availabil",
    "CustomerBooking",
    ENVELOPE + [
        _f("customer_id", str, required=True),
        _f("contractor_id", str, required=True),
        _f("suburb", str, required=True),
        _f("service", str, required=True),
        _f("booking_date", datetime.date),
        _f("start_time", datetime.time),
        _f("budget_min", float, "money"),
        _f("budget_max", float, "money"),
        _f(
            "confirmation_mode",
            str,
            required=True,
            allowed_values=["pending_owner_decision"],
        ),
    ],
)

_register(
    "aud_escrow_and_payout_split",
    "EscrowLedgerEntry",
    ENVELOPE + [
        _f("job_id", str, required=True),
        _f("amount", float, "money", required=True),
        _f("platform_fee", float, "money"),
        _f("contractor_payout", float, "money"),
        _f("customer_signoff", bool),
        _f("payout_released", bool),
    ],
)

_register(
    "contractor_onboarding_and_document_certification",
    "CertificationRecord",
    ENVELOPE + [
        _f("contractor_id", str, required=True),
        _f(
            "document_type",
            str,
            required=True,
            allowed_values=[
                "insurance_certificate",
                "abn",
                "driver_licence",
                "police_check",
                "vehicle_registration",
                "attachment",
            ],
        ),
        _f("document_text", str),
        _f("document_hash", str),
        _f("approver", str),
        _f("decision", str, allowed_values=["pending", "approve", "reject"], certified=True),
        _f("certification_status", str, allowed_values=["pending", "approved", "rejected"], certified=True),
    ],
)

_register(
    "customer_non_release_blocking",
    "ReleaseBlockDecision",
    ENVELOPE + [
        _f("customer_id", str, required=True),
        _f("job_id", str, required=True),
        _f("release_refused", bool),
        _f(
            "reason_code",
            str,
            allowed_values=[
                "not_stated",
                "work_not_completed",
                "work_not_as_described",
                "damage_not_repaired",
                "safety_concern",
            ],
        ),
        _f("blocking_status", str, allowed_values=["blocked", "cleared", "pending"]),
        _f("reason", str),
    ],
)

_register(
    "dispute_cases_with_evidence_and_officer_decision",
    "DisputeCase",
    ENVELOPE + [
        _f("contractor_id", str, required=True),
        _f("job_id", str, required=True),
        _f("case_summary", str, required=True),
        _f("photo_count", float, "quantity", required=True, min=1.0, default=1.0),
        _f("attachment_count", float, "quantity", min=0.0),
        _f(
            "officer_decision",
            str,
            allowed_values=["pending", "release_to_contractor", "refund_customer", "split"],
        ),
        _f("officer_id", str),
        _f("decision_rationale", str),
    ],
)

_register(
    "calendar_sync_and_sms_notifications",
    "NotificationEvent",
    ENVELOPE + [
        _f(
            "event_type",
            str,
            required=True,
            allowed_values=[
                "booking_created",
                "certification_decided",
                "case_opened",
            ],
        ),
        _f("channel", str, allowed_values=["calendar", "sms"]),
        _f("recipient", str),
        _f("message", str),
    ],
)

_register(
    "audit",
    "AuditEntry",
    ENVELOPE + [
        _f("event_name", str, required=True),
        _f("resource_type", str),
        _f("resource_id", str),
        _f("details", str),
        _f("principal_id", str),
    ],
)

_register(
    "code",
    "CodeRun",
    ENVELOPE + [
        _f("language", str, allowed_values=["python", "javascript"]),
        _f("operation", str, allowed_values=["analyze", "execute"]),
        _f("source_code", str, required=True),
    ],
)

_register(
    "construction",
    "ConstructionAnalysis",
    ENVELOPE + [
        _f("document_text", str, required=True),
        _f(
            "analysis_type",
            str,
            allowed_values=["generic", "drawing", "specification", "contract", "schedule"],
        ),
    ],
)

_register(
    "google_drive",
    "DriveRecord",
    ENVELOPE + [
        _f("folder_id", str),
        _f("query", str),
        _f("access_token", str),
    ],
)

_register(
    "insurance",
    "InsuranceAnalysis",
    ENVELOPE + [
        _f("document_text", str, required=True),
        _f(
            "document_type",
            str,
            allowed_values=["generic", "policy", "claim"],
        ),
    ],
)

_register(
    "local_drive",
    "LocalDriveRecord",
    ENVELOPE + [
        _f("file_name", str, required=True),
        _f("content", str),
        _f("operation", str, allowed_values=["list", "write", "read"]),
    ],
)

_register(
    "storage",
    "StoredObject",
    ENVELOPE + [
        _f("filename", str, required=True),
        _f("content", str, required=True),
    ],
)

_register(
    "web",
    "WebFetch",
    ENVELOPE + [
        _f("url", str, required=True),
        _f("operation", str, allowed_values=["extract_links", "extract_text", "fetch"]),
        _f("provider", str, allowed_values=["mock", "live"]),
    ],
)

_register(
    "webhook",
    "WebhookEndpoint",
    ENVELOPE + [
        _f("endpoint_name", str, required=True),
        _f("target_url", str, required=True),
        _f("event_type", str),
    ],
)

_register(
    "email",
    "EmailMessage",
    ENVELOPE + [
        _f("operation", str, allowed_values=["validate_address", "send"]),
        _f("recipient", str, required=True, format="email"),
        _f("subject", str),
        _f("body", str),
    ],
)

MODELS: Dict[str, Type[BaseModel]] = {}
for _capability, (_class_name, _fields) in MODEL_SPECS.items():
    MODELS[_capability] = build_model(_class_name, _capability, _fields)

CAPABILITY_IDS: List[str] = list(MODELS)


def domain_ops_spec(capability_id: str | None = None) -> Dict[str, Any]:
    """A domain_ops SPECS entry for one capability (the S12 drill's shape)."""
    capability = capability_id or CAPABILITY_IDS[0]
    cls = MODELS[capability]
    constraints = getattr(cls, "CONSTRAINTS", {}) or {}
    fields: List[Dict[str, Any]] = []
    for name in cls.FIELDS:
        rules = dict(constraints.get(name) or {})
        value = getattr(cls, name, None)
        if isinstance(value, bool):
            kind = "bool"
        elif isinstance(value, int):
            kind = "int"
        elif isinstance(value, float):
            kind = "float"
        else:
            kind = "str"
        entry: Dict[str, Any] = {"name": name, "type": kind}
        if rules.get("allowed_values"):
            entry["allowed_values"] = list(rules["allowed_values"])
        if rules.get("required"):
            entry["required"] = True
        if rules.get("min") is not None:
            entry["min"] = rules["min"]
        fields.append(entry)
    derived = [
        {"name": name, **dict(decl)}
        for name, decl in (getattr(cls, "DERIVED_FIELDS", {}) or {}).items()
    ]
    return {"entity": capability, "fields": fields, "derived": derived}
