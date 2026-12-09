"""Capability models: the one declaration of each capability's fields.

Every capability's entity is its capability id (the stem of its handler
module). ``FIELDS`` and ``CONSTRAINTS`` are what the WRITER/PRODUCT harness
builds payloads from, so a payload built from this spec is one the route and
handler accept. ``MONEY_FIELDS`` / ``QUANTITY_FIELDS`` carry the declared
typing for money and unit-count fields.

A capability class is deliberately plain (no pydantic): the stored entity is
a row dict, and ``to_dict`` always exposes ``id`` -- ``None`` before it is
stored, the store's identifier after.
"""

from __future__ import annotations

from typing import Any, Dict, List


class Model:
    CAPABILITY_ID = ""
    ENTITY = ""
    FIELDS: List[str] = []
    CONSTRAINTS: Dict[str, Dict[str, Any]] = {}
    MONEY_FIELDS: List[str] = []
    QUANTITY_FIELDS: List[str] = []

    @classmethod
    def from_dict(cls, payload: Dict[str, Any]) -> Dict[str, Any]:
        data = dict(payload or {})
        out: Dict[str, Any] = {}
        for name in cls.FIELDS:
            out[name] = data.get(name)
        out["id"] = data.get("id")
        return out

    @classmethod
    def to_dict(cls, record: Dict[str, Any]) -> Dict[str, Any]:
        data = dict(record or {})
        out = {name: data.get(name) for name in cls.FIELDS}
        out["id"] = data.get("id")
        return out


CUSTOMER_STATUSES = ["enquiry", "quoted", "booked", "in_progress", "completed", "paid"]
DISPATCH_STATUSES = ["incoming", "upcoming", "assigned", "completed"]
DOCUMENT_TYPES = ["quote", "invoice"]
TAX_TREATMENTS = ["exclusive", "none"]
CLAIM_MODES = ["office_assign", "claim_pool"]
CLAIM_OPERATIONS = ["offer", "accept"]
CONFIG_NAMESPACES = ["platform", "business", "pricing", "notification"]


class CustomerRecords(Model):
    CAPABILITY_ID = "customer_records"
    ENTITY = "customer_records"
    full_name: str
    phone: str
    email: str
    service_address: str
    notes: str
    FIELDS = ["full_name", "phone", "email", "service_address", "notes"]
    CONSTRAINTS = {
        "full_name": {"required": True},
        "phone": {"required": True},
        "email": {"format": "email"},
        "service_address": {"required": True},
        "notes": {},
    }


class BookingManagement(Model):
    CAPABILITY_ID = "booking_management"
    ENTITY = "booking_management"
    customer_id: str
    contractor_id: str
    service: str
    property_type: str
    rooms: int
    requested_at: str
    price: float
    status: str
    notes: str
    FIELDS = ["customer_id", "contractor_id", "service", "property_type", "rooms",
              "requested_at", "price", "status", "notes"]
    CONSTRAINTS = {
        "customer_id": {"required": True},
        "service": {"required": True},
        "rooms": {"required": True, "type": "quantity", "min": 1},
        "requested_at": {"required": True, "format": "datetime"},
        "price": {"type": "money"},
        "status": {"required": True, "allowed_values": CUSTOMER_STATUSES},
        "property_type": {},
        "contractor_id": {},
        "notes": {},
    }
    MONEY_FIELDS = ["price"]
    QUANTITY_FIELDS = ["rooms"]


class ContractorRoster(Model):
    CAPABILITY_ID = "contractor_roster"
    ENTITY = "contractor_roster"
    full_name: str
    phone: str
    email: str
    service_area: str
    capacity: int
    active: bool
    specialties: str
    FIELDS = ["full_name", "phone", "email", "service_area", "capacity", "active", "specialties"]
    CONSTRAINTS = {
        "full_name": {"required": True},
        "phone": {"required": True},
        "email": {"format": "email"},
        "capacity": {"type": "quantity", "min": 1},
    }
    QUANTITY_FIELDS = ["capacity"]


class OfficeDispatchView(Model):
    CAPABILITY_ID = "office_dispatch_view"
    ENTITY = "office_dispatch_view"
    booking_id: str
    contractor_id: str
    requested_at: str
    suburb: str
    status: str
    job_id: str
    required_skill: str
    FIELDS = ["booking_id", "contractor_id", "requested_at", "suburb", "status",
              "job_id", "required_skill"]
    CONSTRAINTS = {
        "booking_id": {"required": True},
        # An incoming job is listed before the office assigns it, so the
        # contractor is named on assignment, not on intake.
        "contractor_id": {"required": False},
        "status": {"allowed_values": DISPATCH_STATUSES},
    }


class QuotesAndInvoices(Model):
    CAPABILITY_ID = "quotes_and_invoices"
    ENTITY = "quotes_and_invoices"
    booking_id: str
    customer_id: str
    service: str
    rooms: int
    price: float
    tax_treatment: str
    tax_amount: float
    total: float
    deposit: float
    document_type: str
    currency: str
    FIELDS = ["booking_id", "customer_id", "service", "rooms", "price", "tax_treatment",
              "tax_amount", "total", "deposit", "document_type", "currency"]
    CONSTRAINTS = {
        "booking_id": {"required": True},
        "price": {"type": "money"},
        "tax_treatment": {"allowed_values": TAX_TREATMENTS},
        "tax_amount": {"type": "money"},
        "total": {"type": "money"},
        "deposit": {"type": "money"},
        "document_type": {"required": True, "allowed_values": DOCUMENT_TYPES},
        "rooms": {"type": "quantity", "min": 1},
        "currency": {},
        "customer_id": {},
        "service": {},
    }
    MONEY_FIELDS = ["price", "tax_amount", "total", "deposit"]
    QUANTITY_FIELDS = ["rooms"]


class ContractorFieldView(Model):
    CAPABILITY_ID = "contractor_field_view"
    ENTITY = "contractor_field_view"
    contractor_id: str
    booking_id: str
    service_address: str
    contact_phone: str
    requested_at: str
    status: str
    FIELDS = ["contractor_id", "booking_id", "service_address", "contact_phone",
              "requested_at", "status"]
    CONSTRAINTS = {
        # A contractor key (CONTRACTOR_TOKENS) may supply the identity; the
        # office bearer may name any contractor, so the field is optional at
        # the edge and the handler resolves it.
        "contractor_id": {"required": False},
        "status": {"allowed_values": CUSTOMER_STATUSES},
    }


class ClaimPoolModeOptional(Model):
    CAPABILITY_ID = "claim_pool_mode_optional"
    ENTITY = "claim_pool_mode_optional"
    booking_id: str
    contractor_id: str
    offer_amount: float
    mode: str
    status: str
    operation: str
    FIELDS = ["booking_id", "contractor_id", "offer_amount", "mode", "status", "operation"]
    CONSTRAINTS = {
        "booking_id": {"required": True},
        "mode": {"required": True, "allowed_values": CLAIM_MODES},
        "offer_amount": {"type": "money"},
        "operation": {"allowed_values": CLAIM_OPERATIONS},
        "status": {},
        "contractor_id": {},
    }
    MONEY_FIELDS = ["offer_amount"]


class DocumentUploadAndPriceList(Model):
    CAPABILITY_ID = "document_upload_and_price_list"
    ENTITY = "document_upload_and_price_list"
    filename: str
    content_type: str
    content: str
    question: str
    document_id: str
    chunk_count: int
    FIELDS = ["filename", "content_type", "content", "question", "document_id", "chunk_count"]
    CONSTRAINTS = {
        "filename": {"required": True},
        "content": {"required": True},
        "chunk_count": {"type": "quantity", "min": 0},
    }
    QUANTITY_FIELDS = ["chunk_count"]


class Audit(Model):
    CAPABILITY_ID = "audit"
    ENTITY = "audit"
    actor: str
    event: str
    resource_type: str
    resource_id: str
    details: str
    FIELDS = ["actor", "event", "resource_type", "resource_id", "details"]
    CONSTRAINTS = {"event": {"required": True}}


class Capture(Model):
    CAPABILITY_ID = "capture"
    ENTITY = "capture"
    raw_text: str
    source: str
    tags: str
    FIELDS = ["raw_text", "source", "tags"]
    CONSTRAINTS = {"raw_text": {"required": True}}


class Code(Model):
    CAPABILITY_ID = "code"
    ENTITY = "code"
    code: str
    language: str
    operation: str
    purpose: str
    FIELDS = ["code", "language", "operation", "purpose"]
    CONSTRAINTS = {"code": {"required": True}}


class Config(Model):
    CAPABILITY_ID = "config"
    ENTITY = "config"
    key: str
    value: str
    namespace: str
    FIELDS = ["key", "value", "namespace"]
    CONSTRAINTS = {"key": {"required": True}, "namespace": {"allowed_values": CONFIG_NAMESPACES}}


class Email(Model):
    CAPABILITY_ID = "email"
    ENTITY = "email"
    to_address: str
    subject: str
    body: str
    template: str
    FIELDS = ["to_address", "subject", "body", "template"]
    CONSTRAINTS = {"to_address": {"required": True, "format": "email"},
                   "subject": {"required": True},
                   "body": {"required": True}}


class Team(Model):
    CAPABILITY_ID = "team"
    ENTITY = "team"
    user_id: str
    name: str
    slug: str
    plan: str
    role: str
    FIELDS = ["user_id", "name", "slug", "plan", "role"]
    CONSTRAINTS = {"user_id": {"required": True}, "name": {"required": True}}


class Voice(Model):
    CAPABILITY_ID = "voice"
    ENTITY = "voice"
    text: str
    language: str
    operation: str
    provider: str
    FIELDS = ["text", "language", "operation", "provider"]
    CONSTRAINTS = {"text": {"required": True}}


class Notification(Model):
    CAPABILITY_ID = "notification"
    ENTITY = "notification"
    recipient: str
    topic: str
    message: str
    channel: str
    FIELDS = ["recipient", "topic", "message", "channel"]
    CONSTRAINTS = {"recipient": {"required": True}, "message": {"required": True}}


_CLASSES = [CustomerRecords, BookingManagement, ContractorRoster, OfficeDispatchView,
            QuotesAndInvoices, ContractorFieldView, ClaimPoolModeOptional,
            DocumentUploadAndPriceList, Audit, Capture, Code, Config, Email, Team,
            Voice, Notification]

MODELS: Dict[str, type] = {cls.CAPABILITY_ID: cls for cls in _CLASSES}


def entity_of(capability_id: str) -> str:
    cls = MODELS.get(capability_id)
    return getattr(cls, "ENTITY", capability_id) if cls else capability_id
