"""Capability models: FIELDS, CONSTRAINTS, money/quantity declarations.

Every capability owns exactly one entity whose name is the capability id.
``to_dict()`` always exposes ``id`` (None before the row is stored) because
the route envelope and the lifecycle suite read the record back by it.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List


class BaseModel:
    ENTITY = ""
    FIELDS: List[str] = ["reference", "status"]
    CONSTRAINTS: Dict[str, Dict[str, Any]] = {}
    MONEY_FIELDS: List[str] = []
    QUANTITY_FIELDS: List[str] = []
    _FIELD_PY: Dict[str, str] = {}

    def __init__(self, **values: Any) -> None:
        self.id = values.get("id")
        for name in self.FIELDS:
            setattr(self, name, values.get(name))

    @classmethod
    def from_dict(cls, payload: Dict[str, Any] | None) -> "BaseModel":
        data = dict(payload or {})
        return cls(**{name: data.get(name) for name in cls.FIELDS}, id=data.get("id"))

    def to_dict(self) -> Dict[str, Any]:
        out = {name: getattr(self, name, None) for name in self.FIELDS}
        out["id"] = getattr(self, "id", None)
        return out


class PaymentCertificateLifecycle(BaseModel):
    ENTITY = "payment_certificate_lifecycle"
    reference: str
    status: str
    certificate_number: str
    measured_value: float
    assessed_value: float
    previously_certified: float
    deductions: float
    retention_amount: float
    delay_damages_amount: float
    net_amount_due: float
    certificate_status: str
    FIELDS = [
        "reference", "status", "certificate_number", "measured_value",
        "assessed_value", "previously_certified", "deductions",
        "retention_amount", "delay_damages_amount", "net_amount_due",
        "certificate_status",
    ]
    CONSTRAINTS = {
        "status": {"allowed_values": ["open", "in_progress", "closed"]},
        "certificate_status": {
            "allowed_values": ["draft", "submitted", "reviewed", "certified", "paid"]
        },
    }
    MONEY_FIELDS = [
        "measured_value", "assessed_value", "previously_certified",
        "deductions", "retention_amount", "delay_damages_amount", "net_amount_due",
    ]
    QUANTITY_FIELDS = []


class RetentionAutoCalculation(BaseModel):
    ENTITY = "retention_auto_calculation"
    reference: str
    status: str
    certificate_reference: str
    certified_amount: float
    retention_rate: float
    retention_cap: float
    previously_retained: float
    retention_amount: float
    ledger_balance: float
    release_trigger: str
    release_amount: float
    FIELDS = [
        "reference", "status", "certificate_reference", "certified_amount",
        "retention_rate", "retention_cap", "previously_retained",
        "retention_amount", "ledger_balance", "release_trigger", "release_amount",
    ]
    CONSTRAINTS = {
        "status": {"allowed_values": ["open", "in_progress", "closed"]},
        "release_trigger": {
            "allowed_values": ["none", "practical_completion", "defects_liability_expiry"]
        },
        "retention_rate": {"min": 0.0, "max": 1.0},
        "retention_cap": {"min": 0.0},
        "previously_retained": {"min": 0.0},
    }
    MONEY_FIELDS = [
        "certified_amount", "retention_cap", "previously_retained",
        "retention_amount", "ledger_balance", "release_amount",
    ]
    QUANTITY_FIELDS = ["retention_rate"]


class DelayDamagesAccrual(BaseModel):
    ENTITY = "delay_damages_accrual"
    reference: str
    status: str
    completion_date: date
    revised_completion_date: date
    as_of_date: date
    delay_damages_rate: float
    rate_period: str
    delay_damages_cap: float
    days_late: float
    accrued_amount: float
    capped: bool
    calculation_trail: str
    FIELDS = [
        "reference", "status", "completion_date", "revised_completion_date",
        "as_of_date", "delay_damages_rate", "rate_period", "delay_damages_cap",
        "days_late", "accrued_amount", "capped", "calculation_trail",
    ]
    CONSTRAINTS = {
        "status": {"allowed_values": ["open", "in_progress", "closed"]},
        "rate_period": {"allowed_values": ["day", "week"]},
        "delay_damages_cap": {"min": 0.0},
    }
    MONEY_FIELDS = ["delay_damages_rate", "delay_damages_cap", "accrued_amount"]
    QUANTITY_FIELDS = ["days_late"]


class ClientReviewerSignoffRouting(BaseModel):
    ENTITY = "client_reviewer_signoff_routing"
    reference: str
    status: str
    certificate_reference: str
    reviewer: str
    routed_to: str
    decision: str
    decided_at: datetime
    final: bool
    FIELDS = [
        "reference", "status", "certificate_reference", "reviewer",
        "routed_to", "decision", "decided_at", "final",
    ]
    CONSTRAINTS = {
        "status": {"allowed_values": ["open", "in_progress", "closed"]},
        "decision": {"allowed_values": ["pending", "approved", "rejected"]},
    }
    MONEY_FIELDS = []
    QUANTITY_FIELDS = []


class ContractCommercialSettings(BaseModel):
    ENTITY = "contract_commercial_settings"
    reference: str
    status: str
    contract_sum: float
    retention_rate: float
    retention_cap: float
    retention_release_terms: str
    delay_damages_rate: float
    delay_damages_period: str
    delay_damages_cap: float
    contractual_completion_date: date
    certification_terms: str
    interest_terms: str
    FIELDS = [
        "reference", "status", "contract_sum", "retention_rate",
        "retention_cap", "retention_release_terms", "delay_damages_rate",
        "delay_damages_period", "delay_damages_cap",
        "contractual_completion_date", "certification_terms", "interest_terms",
    ]
    CONSTRAINTS = {
        "status": {"allowed_values": ["open", "in_progress", "closed"]},
        "delay_damages_period": {"allowed_values": ["day", "week"]},
        "retention_rate": {"min": 0.0, "max": 1.0},
        "contract_sum": {"min": 0.0},
    }
    MONEY_FIELDS = [
        "contract_sum", "retention_cap", "delay_damages_rate", "delay_damages_cap",
    ]
    QUANTITY_FIELDS = ["retention_rate"]


class RoleBasedPermissions(BaseModel):
    ENTITY = "role_based_permissions"
    reference: str
    status: str
    principal: str
    role: str
    permission: str
    allowed: bool
    FIELDS = ["reference", "status", "principal", "role", "permission", "allowed"]
    CONSTRAINTS = {
        "status": {"allowed_values": ["open", "in_progress", "closed"]},
        "role": {
            "allowed_values": [
                "contracts_manager", "quantity_surveyor", "site_engineer",
                "finance", "client_reviewer",
            ]
        },
    }
    MONEY_FIELDS = []
    QUANTITY_FIELDS = []


class CertificateAuditHistory(BaseModel):
    ENTITY = "certificate_audit_history"
    reference: str
    status: str
    certificate_reference: str
    actor: str
    event: str
    changes: str
    recorded_at: datetime
    FIELDS = [
        "reference", "status", "certificate_reference", "actor", "event",
        "changes", "recorded_at",
    ]
    CONSTRAINTS = {"status": {"allowed_values": ["open", "in_progress", "closed"]}}
    MONEY_FIELDS = []
    QUANTITY_FIELDS = []


class Code(BaseModel):
    ENTITY = "code"
    reference: str
    status: str
    code: str
    operation: str
    FIELDS = ["reference", "status", "code", "operation"]
    CONSTRAINTS = {
        "status": {"allowed_values": ["open", "in_progress", "closed"]},
        "operation": {"allowed_values": ["analyze"]},
    }
    MONEY_FIELDS = []
    QUANTITY_FIELDS = []


class Config(BaseModel):
    ENTITY = "config"
    reference: str
    status: str
    key: str
    value: str
    FIELDS = ["reference", "status", "key", "value"]
    CONSTRAINTS = {"status": {"allowed_values": ["open", "in_progress", "closed"]}}
    MONEY_FIELDS = []
    QUANTITY_FIELDS = []


class Review(BaseModel):
    ENTITY = "review"
    reference: str
    status: str
    review_reference: str
    decision: str
    notes: str
    FIELDS = ["reference", "status", "review_reference", "decision", "notes"]
    CONSTRAINTS = {
        "status": {"allowed_values": ["open", "in_progress", "closed"]},
        "decision": {"allowed_values": ["approved", "rejected", "pending"]},
    }
    MONEY_FIELDS = []
    QUANTITY_FIELDS = []


class Team(BaseModel):
    ENTITY = "team"
    reference: str
    status: str
    team_reference: str
    member: str
    role: str
    FIELDS = ["reference", "status", "team_reference", "member", "role"]
    CONSTRAINTS = {
        "status": {"allowed_values": ["open", "in_progress", "closed"]},
        "role": {
            "allowed_values": [
                "contracts_manager", "quantity_surveyor", "site_engineer",
                "finance", "client_reviewer",
            ]
        },
    }
    MONEY_FIELDS = []
    QUANTITY_FIELDS = []


class Workflow(BaseModel):
    ENTITY = "workflow"
    reference: str
    status: str
    pipeline: str
    steps: str
    FIELDS = ["reference", "status", "pipeline", "steps"]
    CONSTRAINTS = {"status": {"allowed_values": ["open", "in_progress", "closed"]}}
    MONEY_FIELDS = []
    QUANTITY_FIELDS = []


class Notification(BaseModel):
    ENTITY = "notification"
    reference: str
    status: str
    recipient: str
    message: str
    channel: str
    FIELDS = ["reference", "status", "recipient", "message", "channel"]
    CONSTRAINTS = {
        "status": {"allowed_values": ["open", "in_progress", "closed"]},
        "channel": {"allowed_values": ["mcp", "email", "webhook", "smtp", "slack"]},
    }
    MONEY_FIELDS = []
    QUANTITY_FIELDS = []


MODELS: Dict[str, type] = {
    "payment_certificate_lifecycle": PaymentCertificateLifecycle,
    "retention_auto_calculation": RetentionAutoCalculation,
    "delay_damages_accrual": DelayDamagesAccrual,
    "client_reviewer_signoff_routing": ClientReviewerSignoffRouting,
    "contract_commercial_settings": ContractCommercialSettings,
    "role_based_permissions": RoleBasedPermissions,
    "certificate_audit_history": CertificateAuditHistory,
    "code": Code,
    "config": Config,
    "review": Review,
    "team": Team,
    "workflow": Workflow,
    "notification": Notification,
}

__all__ = ["MODELS", "BaseModel"] + [cls.__name__ for cls in MODELS.values()]
