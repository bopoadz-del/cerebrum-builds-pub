"""Declared capability models.

``MODELS`` maps every capability id to a dataclass carrying ``FIELDS``,
``CONSTRAINTS``, ``from_dict`` and ``to_dict``. ``to_dict`` always exposes an
``id`` (None before storage), because routes and tests read it back.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields
from typing import Any, ClassVar, Dict, List, Optional

from app.suburbs import QUEENSLAND_SUBURBS

ENVELOPE_STATUS = ["open", "in_progress", "closed"]

_BASE_CONSTRAINTS: Dict[str, Dict[str, Any]] = {
    "reference": {"required": True, "type": "str"},
    "status": {
        "required": True,
        "type": "str",
        "allowed_values": list(ENVELOPE_STATUS),
    },
}


@dataclass
class Record:
    """Common envelope every capability record carries."""

    id: Optional[str] = None
    reference: str = ""
    status: str = "open"
    created_at: Optional[str] = None
    updated_at: Optional[str] = None

    FIELDS: ClassVar[List[str]] = []
    CONSTRAINTS: ClassVar[Dict[str, Dict[str, Any]]] = {}
    ENTITY: ClassVar[str] = ""
    MONEY_FIELDS: ClassVar[tuple] = ()
    QUANTITY_FIELDS: ClassVar[tuple] = ()

    def to_dict(self) -> Dict[str, Any]:
        out = asdict(self)
        out["id"] = self.id
        out.pop("FIELDS", None)
        out.pop("CONSTRAINTS", None)
        return out

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> "Record":
        payload = dict(data or {})
        names = {f.name for f in fields(cls)}
        clean = {key: value for key, value in payload.items() if key in names}
        return cls(**clean)


def _constraints(**extra: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    merged = {key: dict(value) for key, value in _BASE_CONSTRAINTS.items()}
    merged.update(extra)
    return merged


@dataclass
class SubcontractorProfile(Record):
    business_name: str = ""
    trade: str = ""
    service_name: str = ""
    service_description: str = ""
    duration_minutes: float = 60.0
    price_aud: float = 0.0
    requirements: str = ""
    active_suburbs: str = ""

    FIELDS = [
        "reference", "status", "business_name", "trade", "service_name",
        "service_description", "duration_minutes", "price_aud", "requirements",
        "active_suburbs",
    ]
    ENTITY = "subcontractor_profiles_and_service_menu"
    MONEY_FIELDS = ("price_aud",)
    QUANTITY_FIELDS = ("duration_minutes",)
    CONSTRAINTS = _constraints(
        price_aud={"type": "money"},
        duration_minutes={"type": "quantity"},
    )


@dataclass
class SuburbCoverage(Record):
    contractor_id: str = ""
    suburbs: str = ""
    working_days: str = ""
    working_hours: str = ""
    time_off: str = ""
    upcoming_jobs: str = ""

    FIELDS = [
        "reference", "status", "contractor_id", "suburbs", "working_days",
        "working_hours", "time_off", "upcoming_jobs",
    ]
    ENTITY = "suburb_coverage_and_availability"
    CONSTRAINTS = _constraints(
        suburbs={"allowed_values": list(QUEENSLAND_SUBURBS)},
        working_days={
            "allowed_values": [
                "Mon,Tue,Wed,Thu,Fri",
                "Mon,Tue,Wed,Thu,Fri,Sat",
                "Mon,Tue,Wed,Thu,Fri,Sat,Sun",
            ]
        },
        working_hours={
            "allowed_values": ["08:00-17:00", "07:00-15:00", "09:00-17:00"]
        },
        time_off={"type": "date"},
    )


@dataclass
class Booking(Record):
    customer_id: str = ""
    contractor_id: str = ""
    service_name: str = ""
    suburb: str = ""
    booking_date: str = ""
    slot: str = ""
    state: str = ""
    amount_aud: float = 0.0

    FIELDS = [
        "reference", "status", "customer_id", "contractor_id", "service_name",
        "suburb", "booking_date", "slot", "state", "amount_aud",
    ]
    ENTITY = "booking_search_and_lifecycle"
    MONEY_FIELDS = ("amount_aud",)
    CONSTRAINTS = _constraints(
        amount_aud={"type": "money"},
        booking_date={"type": "date"},
        slot={"type": "time"},
    )


@dataclass
class EscrowLedger(Record):
    booking_id: str = ""
    amount_aud: float = 0.0
    platform_commission_aud: float = 0.0
    contractor_payout_aud: float = 0.0
    gst_treatment: str = ""
    tax_aud: float = 0.0
    ledger_action: str = ""

    FIELDS = [
        "reference", "status", "booking_id", "amount_aud",
        "platform_commission_aud", "contractor_payout_aud", "gst_treatment",
        "tax_aud", "ledger_action",
    ]
    ENTITY = "escrow_payments_and_commission_split"
    MONEY_FIELDS = ("amount_aud", "platform_commission_aud", "contractor_payout_aud", "tax_aud")
    CONSTRAINTS = _constraints(
        amount_aud={"type": "money"},
        platform_commission_aud={"type": "money"},
        contractor_payout_aud={"type": "money"},
        tax_aud={"type": "money"},
        gst_treatment={"allowed_values": ["inclusive", "exclusive", "unset"]},
        ledger_action={
            "allowed_values": ["hold", "release", "partial_release", "refund"]
        },
    )


@dataclass
class ComplianceRecord(Record):
    contractor_id: str = ""
    document_type: str = ""
    document_version: str = ""
    expires_on: str = ""
    ai_recommendation: str = ""
    ai_reason: str = ""
    decision: str = ""
    decision_reason: str = ""
    decided_by: str = ""
    decided_at: str = ""

    FIELDS = [
        "reference", "status", "contractor_id", "document_type",
        "document_version", "expires_on", "ai_recommendation", "ai_reason",
        "decision", "decision_reason", "decided_by", "decided_at",
    ]
    ENTITY = "compliance_certification_and_audit"
    CONSTRAINTS = _constraints(
        document_type={
            "allowed_values": [
                "certificate", "police_check", "public_liability_insurance",
                "child_clearance", "trade_licence",
            ]
        },
        ai_recommendation={"allowed_values": ["approve", "reject", "needs_more_info"]},
        decision={"allowed_values": ["pending", "approve", "reject", "request_reupload"]},
        expires_on={"type": "date"},
    )


@dataclass
class DisputeCase(Record):
    booking_id: str = ""
    contractor_id: str = ""
    customer_id: str = ""
    description: str = ""
    attachments: str = ""
    ai_summary: str = ""
    ai_recommendation: str = ""
    officer_decision: str = ""
    customer_blocked: bool = False
    block_reason: str = ""

    FIELDS = [
        "reference", "status", "booking_id", "contractor_id", "customer_id",
        "description", "attachments", "ai_summary", "ai_recommendation",
        "officer_decision", "customer_blocked", "block_reason",
    ]
    ENTITY = "disputes_cases_and_customer_blocking"
    CONSTRAINTS = _constraints(
        officer_decision={"allowed_values": ["pending", "release_to_contractor", "refund_customer", "partial_split"]},
    )


@dataclass
class NotificationRecord(Record):
    event_type: str = ""
    channel: str = ""
    recipient: str = ""
    subject: str = ""
    message: str = ""
    calendar_sync: bool = False
    drive_document_id: str = ""

    FIELDS = [
        "reference", "status", "event_type", "channel", "recipient", "subject",
        "message", "calendar_sync", "drive_document_id",
    ]
    ENTITY = "notifications_and_integrations"
    CONSTRAINTS = _constraints(
        channel={"allowed_values": ["email", "sms"]},
        recipient={"format": "email"},
    )


@dataclass
class AdminDashboard(Record):
    role: str = ""
    actor: str = ""
    bookings_total: int = 0
    escrow_balance_aud: float = 0.0
    pending_certifications: int = 0
    open_cases: int = 0
    blocked_customers: int = 0
    expiring_documents: int = 0

    FIELDS = [
        "reference", "status", "role", "actor", "bookings_total",
        "escrow_balance_aud", "pending_certifications", "open_cases",
        "blocked_customers", "expiring_documents",
    ]
    ENTITY = "admin_dashboard_and_roles"
    MONEY_FIELDS = ("escrow_balance_aud",)
    CONSTRAINTS = _constraints(
        role={"allowed_values": ["owner", "platform_officer", "contractor"]},
        escrow_balance_aud={"type": "money"},
    )


@dataclass
class AuditRecord(Record):
    actor: str = ""
    action: str = ""
    entity: str = ""
    entity_id: str = ""
    details: str = ""

    FIELDS = ["reference", "status", "actor", "action", "entity", "entity_id", "details"]
    ENTITY = "audit"
    CONSTRAINTS = _constraints()


@dataclass
class AuditChainRecord(Record):
    action_type: str = ""
    principal_id: str = ""
    payload: str = ""
    previous_hash: str = ""
    record_hash: str = ""

    FIELDS = [
        "reference", "status", "action_type", "principal_id", "payload",
        "previous_hash", "record_hash",
    ]
    ENTITY = "audit_chain"
    CONSTRAINTS = _constraints()


@dataclass
class CodeRecord(Record):
    language: str = ""
    source: str = ""

    FIELDS = ["reference", "status", "language", "source"]
    ENTITY = "code"
    CONSTRAINTS = _constraints(language={"allowed_values": ["python", "javascript"]})


@dataclass
class ConfigRecord(Record):
    block: str = ""
    key: str = ""
    value: str = ""

    FIELDS = ["reference", "status", "block", "key", "value"]
    ENTITY = "config"
    CONSTRAINTS = _constraints()


@dataclass
class DashboardRecord(Record):
    layout: str = ""
    widgets: str = ""
    metrics: str = ""

    FIELDS = ["reference", "status", "layout", "widgets", "metrics"]
    ENTITY = "dashboard"
    CONSTRAINTS = _constraints()


@dataclass
class EmailRecord(Record):
    to: str = ""
    subject: str = ""
    body: str = ""

    FIELDS = ["reference", "status", "to", "subject", "body"]
    ENTITY = "email"
    CONSTRAINTS = _constraints(to={"format": "email"})


@dataclass
class GoogleDriveRecord(Record):
    folder_id: str = ""
    file_name: str = ""
    mime_type: str = ""

    FIELDS = ["reference", "status", "folder_id", "file_name", "mime_type"]
    ENTITY = "google_drive"
    CONSTRAINTS = _constraints()


@dataclass
class InsuranceRecord(Record):
    document_text: str = ""
    document_type: str = ""
    analysis: str = ""

    FIELDS = ["reference", "status", "document_text", "document_type", "analysis"]
    ENTITY = "insurance"
    CONSTRAINTS = _constraints()


@dataclass
class PaymentEscrowRecord(Record):
    payment_id: str = ""
    booking_id: str = ""
    amount_aud: float = 0.0
    currency: str = ""
    operation: str = ""

    FIELDS = [
        "reference", "status", "payment_id", "booking_id", "amount_aud",
        "currency", "operation",
    ]
    ENTITY = "payment_escrow"
    MONEY_FIELDS = ("amount_aud",)
    CONSTRAINTS = _constraints(
        amount_aud={"type": "money"},
        operation={
            "allowed_values": ["hold", "fee_quote", "release", "partial_release", "refund"]
        },
    )


@dataclass
class ReviewRecord(Record):
    entity_id: str = ""
    rating: int = 0
    comment: str = ""
    decision: str = ""

    FIELDS = ["reference", "status", "entity_id", "rating", "comment", "decision"]
    ENTITY = "review"
    CONSTRAINTS = _constraints(
        rating={"type": "int", "min": 1, "max": 5},
        decision={"allowed_values": ["approve", "reject", "hide"]},
    )


@dataclass
class SearchRecord(Record):
    query: str = ""
    results: str = ""

    FIELDS = ["reference", "status", "query", "results"]
    ENTITY = "search"
    CONSTRAINTS = _constraints()


@dataclass
class VersionRecord(Record):
    version: str = ""
    component: str = ""
    changelog: str = ""

    FIELDS = ["reference", "status", "version", "component", "changelog"]
    ENTITY = "version"
    CONSTRAINTS = _constraints()


@dataclass
class LocalDriveRecord(Record):
    path: str = ""
    file_name: str = ""
    content: str = ""

    FIELDS = ["reference", "status", "path", "file_name", "content"]
    ENTITY = "local_drive"
    CONSTRAINTS = _constraints()


@dataclass
class WebhookRecord(Record):
    url: str = ""
    event: str = ""
    payload: str = ""
    delivery_status: str = ""

    FIELDS = ["reference", "status", "url", "event", "payload", "delivery_status"]
    ENTITY = "webhook"
    CONSTRAINTS = _constraints()


MODELS: Dict[str, Any] = {
    "subcontractor_profiles_and_service_menu": SubcontractorProfile,
    "suburb_coverage_and_availability": SuburbCoverage,
    "booking_search_and_lifecycle": Booking,
    "escrow_payments_and_commission_split": EscrowLedger,
    "compliance_certification_and_audit": ComplianceRecord,
    "disputes_cases_and_customer_blocking": DisputeCase,
    "notifications_and_integrations": NotificationRecord,
    "admin_dashboard_and_roles": AdminDashboard,
    "audit": AuditRecord,
    "audit_chain": AuditChainRecord,
    "code": CodeRecord,
    "config": ConfigRecord,
    "dashboard": DashboardRecord,
    "email": EmailRecord,
    "google_drive": GoogleDriveRecord,
    "insurance": InsuranceRecord,
    "payment_escrow": PaymentEscrowRecord,
    "review": ReviewRecord,
    "search": SearchRecord,
    "version": VersionRecord,
    "local_drive": LocalDriveRecord,
    "webhook": WebhookRecord,
}
