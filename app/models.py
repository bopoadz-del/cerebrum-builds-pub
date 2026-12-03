"""Capability models.

Each class declares the fields the HTTP surface accepts (``FIELDS``), the
constraints on them (``CONSTRAINTS``), and the entity the store persists to
(``ENTITY``). ``to_dict`` always exposes ``id`` -- ``None`` before the route
stores the record, the store identifier after.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional


class ModelBase:
    FIELDS: List[str] = []
    CONSTRAINTS: Dict[str, Dict[str, Any]] = {}
    ENTITY: str = ""
    MONEY_FIELDS: List[str] = []
    QUANTITY_FIELDS: List[str] = []
    _FIELD_PY: Dict[str, str] = {}

    def __init__(self, **values: Any) -> None:
        self.id = values.get("id")
        for name in self.FIELDS:
            setattr(self, name, values.get(name))

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ModelBase":
        return cls(**dict(data or {}))

    def to_dict(self) -> Dict[str, Any]:
        out = {"id": getattr(self, "id", None)}
        for name in self.FIELDS:
            out[name] = getattr(self, name, None)
        return out


class InterimPaymentCertificate(ModelBase):
    ENTITY = "interim_payment_certificates"
    FIELDS = [
        "certificate_number", "contract_reference", "certificate_period",
        "valuation_date", "completion_date", "boq_lines", "measured_amount",
        "previously_certified_amount", "gross_amount", "retention_amount",
        "retention_balance", "delay_damages_amount", "vat_amount", "net_amount",
        "status", "status_trail", "certificate_action", "actor", "actor_role",
        "client_reviewer", "client_response", "signoff_status", "note",
        "retention_authority_label", "delay_damages_authority_label",
        "vat_authority_label", "authority_label",
    ]
    MONEY_FIELDS = [
        "measured_amount", "previously_certified_amount", "gross_amount",
        "retention_amount", "retention_balance", "delay_damages_amount",
        "vat_amount", "net_amount",
    ]
    QUANTITY_FIELDS: List[str] = []
    CONSTRAINTS = {
        "certificate_number": {"type": "str", "required": True},
        "contract_reference": {"type": "str", "required": True},
        "status": {
            "type": "str",
            "allowed_values": [
                "draft", "submitted", "reviewed", "approved", "issued",
                "client_responded", "rejected",
            ],
        },
        "certificate_action": {
            "type": "str",
            "allowed_values": ["raise", "review", "approve", "issue", "record_response"],
        },
        "actor_role": {
            "type": "str",
            "allowed_values": [
                "contracts_manager", "quantity_surveyor", "site_engineer",
                "finance", "client_reviewer",
            ],
        },
        "client_response": {
            "type": "str",
            "allowed_values": ["pending", "accepted", "accepted_with_comments", "rejected"],
        },
    }
    id: Optional[int] = None
    certificate_number: str = ""
    contract_reference: str = ""
    certificate_period: str = ""
    valuation_date: str = ""
    completion_date: str = ""
    boq_lines: str = ""
    measured_amount: float = 0.0
    previously_certified_amount: float = 0.0
    gross_amount: float = 0.0
    retention_amount: float = 0.0
    retention_balance: float = 0.0
    delay_damages_amount: float = 0.0
    vat_amount: float = 0.0
    net_amount: float = 0.0
    status: str = "draft"
    status_trail: str = ""
    certificate_action: str = "raise"
    actor: str = ""
    actor_role: str = ""
    client_reviewer: str = ""
    client_response: str = "pending"
    signoff_status: str = "not_routed"
    note: str = ""
    retention_authority_label: str = "layer 3: formulas (kernel universal:tax_amount_v1)"
    delay_damages_authority_label: str = "layer 3: formulas (kernel universal:late_fee_simple_v1)"
    vat_authority_label: str = "layer 3: formulas (kernel universal:tax_amount_v1)"
    authority_label: str = "layer 3: formulas"


class CommercialSettings(ModelBase):
    ENTITY = "commercial_settings_control"
    # ``settings_action`` is deliberately not a field of this capability's
    # POST contract: a POST carries a settings version to store, while reads
    # are the GET routes. Declaring a read action here let a schema-built
    # payload (which samples the vocabulary) skip persistence entirely.
    FIELDS = [
        "contract_reference", "retention_percentage", "retention_cap",
        "retention_release_trigger", "retention_half_release_fraction",
        "delay_damages_rate", "delay_damages_cap", "delay_damages_grace_days",
        "vat_enabled", "vat_rate", "actor_role", "configured",
        "settings_source", "authority_label", "settings_fingerprint",
        "retention_release_policy", "retention_release_share", "vat_applicable",
    ]
    MONEY_FIELDS = ["retention_cap", "delay_damages_rate", "delay_damages_cap"]
    QUANTITY_FIELDS = [
        "retention_percentage", "retention_half_release_fraction",
        "delay_damages_grace_days", "vat_rate",
    ]
    CONSTRAINTS = {
        "contract_reference": {"type": "str", "required": True},
        "retention_percentage": {"type": "float", "min": 0, "max": 1},
        "retention_release_trigger": {
            "type": "str",
            "allowed_values": ["on_issue", "half_release", "final_release"],
        },
        "actor_role": {
            "type": "str",
            "allowed_values": [
                "contracts_manager", "quantity_surveyor", "site_engineer",
                "finance", "client_reviewer",
            ],
        },
        "vat_enabled": {"type": "bool"},
        "vat_rate": {"type": "float"},
    }
    id: Optional[int] = None
    contract_reference: str = ""
    retention_percentage: float = 0.0
    retention_cap: float = 0.0
    retention_release_trigger: str = "on_issue"
    retention_half_release_fraction: float = 0.0
    delay_damages_rate: float = 0.0
    delay_damages_cap: float = 0.0
    delay_damages_grace_days: int = 0
    vat_enabled: bool = False
    vat_rate: float = 0.0
    actor_role: str = ""
    settings_action: str = "set"
    configured: bool = False
    settings_source: str = ""
    authority_label: str = "layer 2: contract settings"
    settings_fingerprint: str = ""
    retention_release_policy: str = ""
    retention_release_share: float = 0.0
    vat_applicable: bool = False


class RetentionLedgerEntry(ModelBase):
    ENTITY = "retention_ledger"
    FIELDS = [
        "contract_reference", "certificate_reference", "certified_amount",
        "retention_percentage", "retention_withheld", "retention_released",
        "retention_balance", "previous_balance", "retention_cap",
        "release_trigger", "cap_applied", "ledger_action", "authority_label",
    ]
    MONEY_FIELDS = [
        "certified_amount", "retention_withheld", "retention_released",
        "retention_balance", "previous_balance", "retention_cap",
    ]
    QUANTITY_FIELDS = ["retention_percentage"]
    CONSTRAINTS = {
        "contract_reference": {"type": "str", "required": True},
        "retention_percentage": {"type": "float", "min": 0, "max": 1},
        "release_trigger": {
            "type": "str",
            "allowed_values": ["on_issue", "half_release", "final_release"],
        },
        "ledger_action": {"type": "str", "allowed_values": ["calculate", "release"]},
    }
    id: Optional[int] = None
    contract_reference: str = ""
    certificate_reference: str = ""
    certified_amount: float = 0.0
    retention_percentage: float = 0.0
    retention_withheld: float = 0.0
    retention_released: float = 0.0
    retention_balance: float = 0.0
    previous_balance: float = 0.0
    retention_cap: float = 0.0
    release_trigger: str = "on_issue"
    cap_applied: bool = False
    ledger_action: str = "calculate"
    authority_label: str = "layer 3: formulas"


class DelayDamagesDeduction(ModelBase):
    ENTITY = "delay_damages_deduction"
    FIELDS = [
        "contract_reference", "certificate_reference", "completion_date", "period_end_date",
        "delay_damages_rate", "delay_damages_cap", "previously_deducted",
        "days_late", "deduction_amount", "cap_reached",
        "traced_completion_date", "deduction_action",
        "damages_due", "incremental_due", "cap_remaining", "cap_remaining_after",
        "authority_label",
    ]
    MONEY_FIELDS = [
        "delay_damages_rate", "delay_damages_cap", "previously_deducted",
        "deduction_amount", "damages_due", "incremental_due", "cap_remaining",
        "cap_remaining_after",
    ]
    QUANTITY_FIELDS = ["days_late"]
    CONSTRAINTS = {
        "contract_reference": {"type": "str", "required": True},
        "deduction_action": {"type": "str", "allowed_values": ["calculate"]},
    }
    id: Optional[int] = None
    contract_reference: str = ""
    certificate_reference: str = ""
    completion_date: str = ""
    period_end_date: str = ""
    delay_damages_rate: float = 0.0
    delay_damages_cap: float = 0.0
    previously_deducted: float = 0.0
    days_late: int = 0
    deduction_amount: float = 0.0
    cap_reached: bool = False
    traced_completion_date: str = ""
    deduction_action: str = "calculate"
    damages_due: float = 0.0
    incremental_due: float = 0.0
    cap_remaining: float = 0.0
    cap_remaining_after: float = 0.0
    authority_label: str = "layer 3: formulas"


class ClientReviewerSignoff(ModelBase):
    ENTITY = "client_reviewer_signoff"
    FIELDS = [
        "certificate_reference", "client_reviewer", "signoff_decision",
        "response_note", "routed_at", "responded_at", "channel",
        "signoff_action", "response_state", "delivery_status", "authority_label",
    ]
    MONEY_FIELDS: List[str] = []
    QUANTITY_FIELDS: List[str] = []
    CONSTRAINTS = {
        "certificate_reference": {"type": "str", "required": True},
        "signoff_decision": {
            "type": "str",
            "allowed_values": ["pending", "accepted", "accepted_with_comments", "rejected"],
        },
        "signoff_action": {"type": "str", "allowed_values": ["route", "record_response"]},
    }
    id: Optional[int] = None
    certificate_reference: str = ""
    client_reviewer: str = ""
    signoff_decision: str = "pending"
    response_note: str = ""
    routed_at: str = ""
    responded_at: str = ""
    channel: str = "mcp"
    signoff_action: str = "route"
    response_state: str = ""
    delivery_status: str = ""
    authority_label: str = "layer 4: procedure"


class RoleBasedPermission(ModelBase):
    ENTITY = "role_based_permissions"
    FIELDS = [
        "member_name", "member_role", "resource", "requested_permission",
        "allowed", "permission_action", "role_known", "decision",
        "permissions", "permission_matrix", "authority_label",
    ]
    MONEY_FIELDS: List[str] = []
    QUANTITY_FIELDS: List[str] = []
    CONSTRAINTS = {
        "member_name": {"type": "str", "required": True},
        "member_role": {
            "type": "str",
            "allowed_values": [
                "contracts_manager", "quantity_surveyor", "site_engineer",
                "finance", "client_reviewer",
            ],
        },
        "requested_permission": {
            "type": "str",
            "allowed_values": [
                "raise", "review", "approve", "issue", "configure", "respond",
                "view", "export",
            ],
        },
        "permission_action": {"type": "str", "allowed_values": ["check"]},
    }
    id: Optional[int] = None
    member_name: str = ""
    member_role: str = "quantity_surveyor"
    resource: str = ""
    requested_permission: str = "view"
    allowed: bool = False
    permission_action: str = "check"
    role_known: bool = False
    decision: str = ""
    permissions: str = ""
    permission_matrix: str = ""
    authority_label: str = "layer 1: certified"


class ContractDocumentGrounding(ModelBase):
    ENTITY = "contract_document_grounding"
    FIELDS = [
        "document_id", "document_type", "filename", "source_text",
        "content_hash", "clause_reference", "clause_text", "answer",
        "extracted_clauses", "grounding_action", "authority_label",
    ]
    MONEY_FIELDS: List[str] = []
    QUANTITY_FIELDS: List[str] = []
    CONSTRAINTS = {
        "document_type": {
            "type": "str",
            "allowed_values": ["conditions_of_contract", "bill_of_quantities", "other"],
        },
        "grounding_action": {"type": "str", "allowed_values": ["ingest", "query"]},
    }
    id: Optional[int] = None
    document_id: str = ""
    document_type: str = "conditions_of_contract"
    filename: str = ""
    source_text: str = ""
    content_hash: str = ""
    clause_reference: str = ""
    clause_text: str = ""
    answer: str = ""
    extracted_clauses: str = ""
    grounding_action: str = "ingest"
    authority_label: str = "layer 2: documents"


class CertificateViewExport(ModelBase):
    ENTITY = "certificate_view_and_export"
    FIELDS = [
        "certificate_reference", "export_format", "include_retention",
        "include_delay_damages", "content_type", "export_content",
        "generated_at", "export_action", "authority_label",
    ]
    MONEY_FIELDS: List[str] = []
    QUANTITY_FIELDS: List[str] = []
    CONSTRAINTS = {
        "certificate_reference": {"type": "str", "required": True},
        "export_format": {"type": "str", "allowed_values": ["json", "csv", "html"]},
        "export_action": {"type": "str", "allowed_values": ["view", "export"]},
    }
    id: Optional[int] = None
    certificate_reference: str = ""
    export_format: str = "json"
    include_retention: bool = False
    include_delay_damages: bool = False
    content_type: str = ""
    export_content: str = ""
    generated_at: str = ""
    export_action: str = "export"
    authority_label: str = "layer 3: formulas"


class AuditEvent(ModelBase):
    ENTITY = "audit"
    FIELDS = [
        "event", "entity", "actor", "detail", "audit_action", "entries",
        "entry_id", "ledger_count", "chain_verified", "payload_hash",
        "chain_hash", "request_hash", "records_walked", "authority_label",
    ]
    MONEY_FIELDS: List[str] = []
    QUANTITY_FIELDS: List[str] = []
    CONSTRAINTS = {
        "event": {"type": "str", "required": True},
        "audit_action": {
            "type": "str",
            "allowed_values": ["log", "query", "export", "verify_chain", "get_stats"],
        },
    }
    id: Optional[int] = None
    event: str = ""
    entity: str = ""
    actor: str = ""
    detail: str = ""
    audit_action: str = "log"
    entries: str = ""
    entry_id: str = ""
    ledger_count: int = 0
    chain_verified: bool = False
    payload_hash: str = ""
    chain_hash: str = ""
    request_hash: str = ""
    records_walked: int = 0
    authority_label: str = "layer 4: procedure"


class BillingRecord(ModelBase):
    ENTITY = "billing"
    FIELDS = [
        "certificate_reference", "amount", "currency", "certificates_billed",
        "usage_units", "customer_reference",
        "billing_action", "quota_remaining", "authority_label",
    ]
    MONEY_FIELDS = ["amount"]
    QUANTITY_FIELDS = ["usage_units", "certificates_billed"]
    CONSTRAINTS = {
        "billing_action": {
            "type": "str",
            "allowed_values": ["record_usage", "check_quota"],
        },
    }
    id: Optional[int] = None
    certificate_reference: str = ""
    amount: float = 0.0
    currency: str = ""
    certificates_billed: int = 0
    usage_units: int = 0
    customer_reference: str = ""
    billing_action: str = "record_usage"
    quota_remaining: float = 0.0
    authority_label: str = "layer 3: formulas"


class CodeRecord(ModelBase):
    ENTITY = "code"
    FIELDS = ["snippet", "language", "code_action", "analysis", "authority_label"]
    MONEY_FIELDS: List[str] = []
    QUANTITY_FIELDS: List[str] = []
    CONSTRAINTS = {
        "code_action": {"type": "str", "allowed_values": ["analyze"]},
    }
    id: Optional[int] = None
    snippet: str = ""
    language: str = "python"
    code_action: str = "analyze"
    analysis: str = ""
    authority_label: str = "layer 3: formulas"


class ConstructionRecord(ModelBase):
    ENTITY = "construction"
    FIELDS = [
        "document_text", "analysis_type", "findings", "quantities",
        "construction_action", "authority_label",
    ]
    MONEY_FIELDS: List[str] = []
    QUANTITY_FIELDS: List[str] = []
    CONSTRAINTS = {
        "analysis_type": {
            "type": "str",
            "allowed_values": [
                "generic", "contract", "payment", "drawing", "specification",
                "schedule",
            ],
        },
        "construction_action": {"type": "str", "allowed_values": ["analyze"]},
    }
    id: Optional[int] = None
    document_text: str = ""
    analysis_type: str = "generic"
    findings: str = ""
    quantities: str = ""
    construction_action: str = "analyze"
    authority_label: str = "layer 3: formulas"


class ReviewRecord(ModelBase):
    ENTITY = "review"
    FIELDS = [
        "certificate_reference", "reviewer", "rating", "review_text",
        "review_action", "review_id", "submitted", "reviews", "authority_label",
    ]
    MONEY_FIELDS: List[str] = []
    QUANTITY_FIELDS = ["rating"]
    CONSTRAINTS = {
        "rating": {"type": "int", "min": 1, "max": 5},
        "review_action": {
            "type": "str",
            "allowed_values": [
                "get_reviews", "submit_review", "get_rating",
                "verify_purchase", "get_user_reviews",
            ],
        },
    }
    id: Optional[int] = None
    certificate_reference: str = ""
    reviewer: str = ""
    rating: int = 1
    review_text: str = ""
    review_action: str = "get_reviews"
    review_id: str = ""
    submitted: bool = False
    reviews: str = ""
    authority_label: str = "layer 4: procedure"


class TeamRecord(ModelBase):
    ENTITY = "team"
    FIELDS = [
        "member_name", "member_role", "email", "team_name", "team_action",
        "team_id", "block_role", "target_member", "created", "invited",
        "updated", "invitation_token", "member_count", "authority_label",
    ]
    MONEY_FIELDS: List[str] = []
    QUANTITY_FIELDS: List[str] = []
    CONSTRAINTS = {
        "member_role": {
            "type": "str",
            "allowed_values": [
                "contracts_manager", "quantity_surveyor", "site_engineer",
                "finance", "client_reviewer",
            ],
        },
        "email": {"type": "email", "format": "email"},
        "team_action": {
            "type": "str",
            "allowed_values": [
                "list_teams", "create_team", "get_team", "get_members",
                "invite_member", "set_role", "remove_member",
                "accept_invitation", "check_permission",
            ],
        },
    }
    id: Optional[int] = None
    member_name: str = ""
    member_role: str = "quantity_surveyor"
    email: str = ""
    team_name: str = ""
    team_action: str = "list_teams"
    team_id: str = ""
    block_role: str = ""
    target_member: str = ""
    created: bool = False
    invited: bool = False
    updated: bool = False
    invitation_token: str = ""
    member_count: int = 0
    authority_label: str = "layer 1: certified"


MODELS: Dict[str, type] = {
    "interim_payment_certificates": InterimPaymentCertificate,
    "commercial_settings_control": CommercialSettings,
    "retention_ledger": RetentionLedgerEntry,
    "delay_damages_deduction": DelayDamagesDeduction,
    "client_reviewer_signoff": ClientReviewerSignoff,
    "role_based_permissions": RoleBasedPermission,
    "contract_document_grounding": ContractDocumentGrounding,
    "certificate_view_and_export": CertificateViewExport,
    "audit": AuditEvent,
    "billing": BillingRecord,
    "code": CodeRecord,
    "construction": ConstructionRecord,
    "review": ReviewRecord,
    "team": TeamRecord,
}

CAPABILITY_IDS = list(MODELS)


def entity_of(capability_id: str) -> str:
    cls = MODELS[capability_id]
    return getattr(cls, "ENTITY", capability_id) or capability_id


def fields_for(capability_id: str) -> List[Dict[str, Any]]:
    cls = MODELS[capability_id]
    import typing

    hints = typing.get_type_hints(cls)
    out = []
    for name in cls.FIELDS:
        rules = dict((cls.CONSTRAINTS or {}).get(name) or {})
        hint = hints.get(name, str)
        rules.setdefault("type", _kind(hint))
        item = {"name": name, **rules}
        out.append(item)
    return out


def _kind(hint: Any) -> str:
    import datetime as _dt
    import typing

    args = [a for a in (getattr(hint, "__args__", None) or ()) if a is not type(None)]
    if getattr(hint, "__origin__", None) in (typing.Union, getattr(typing, "UnionType", typing.Union)) and len(args) == 1:
        hint = args[0]
    return {
        int: "int",
        float: "float",
        bool: "bool",
        _dt.datetime: "datetime",
        _dt.date: "date",
        str: "str",
    }.get(hint, "str")


def validate(capability_id: str, payload: Dict[str, Any]):
    """Return (field, reason, allowed) for the first declared violation."""
    cls = MODELS.get(capability_id)
    if cls is None:
        return ("capability", "not_allowed", [])
    constraints = cls.CONSTRAINTS or {}
    for name in cls.FIELDS:
        rules = constraints.get(name) or {}
        value = payload.get(name)
        if rules.get("required") and value in (None, ""):
            return (name, "missing_required", None)
        if value in (None, ""):
            continue
        allowed = rules.get("allowed_values")
        if allowed and value not in allowed:
            return (name, "not_allowed", list(allowed))
        kind = rules.get("type") or _kind(typing_hint(cls, name))
        try:
            if kind == "int" and not isinstance(value, bool):
                int(value)
            elif kind == "float" and not isinstance(value, bool):
                float(value)
            elif kind == "bool" and not isinstance(value, bool):
                if str(value).lower() not in ("true", "false", "1", "0"):
                    raise ValueError
        except (TypeError, ValueError):
            return (name, "invalid_type", None)
    return None


def typing_hint(cls: type, name: str):
    import typing

    return typing.get_type_hints(cls).get(name, str)
