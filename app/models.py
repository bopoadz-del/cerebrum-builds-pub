"""Entity models for the Product Platform capabilities.

Every capability has one entity (its capability id), one table (alembic
0001_baseline) and one model class here. ``FIELDS`` is the declared input
contract the HTTP route validates against; ``CONSTRAINTS`` carries the
required flags, vocabularies and formats so the schema sample a probe builds
is a payload this product accepts.
"""

from __future__ import annotations

from typing import Any, Dict, List


FORMULA_IDS = [
    "universal:break_even_revenue_v1",
    "universal:break_even_units_v1",
    "universal:cash_conversion_cycle_v1",
    "universal:compound_annual_growth_rate_v1",
    "universal:compound_interest_amount_v1",
    "universal:contribution_margin_per_unit_v1",
    "universal:contribution_margin_ratio_v1",
    "universal:current_ratio_v1",
    "universal:days_inventory_outstanding_v1",
    "universal:days_payable_outstanding_v1",
    "universal:days_sales_outstanding_v1",
    "universal:discount_amount_v1",
    "universal:gross_from_net_v1",
    "universal:gross_margin_ratio_v1",
    "universal:gross_profit_v1",
    "universal:inventory_turnover_v1",
    "universal:late_fee_simple_v1",
    "universal:markup_on_cost_v1",
    "universal:net_from_gross_v1",
    "universal:net_price_after_discount_v1",
    "universal:net_profit_margin_v1",
    "universal:period_over_period_growth_v1",
    "universal:price_from_margin_v1",
    "universal:price_from_markup_v1",
    "universal:proration_v1",
    "universal:quick_ratio_v1",
    "universal:receivables_aging_buckets_v1",
    "universal:simple_interest_v1",
    "universal:straight_line_depreciation_v1",
    "universal:tax_amount_v1",
    "universal:working_capital_v1",
]


class BaseModel:
    """Small, explicit model: declared fields, no magic, stable serialization."""

    FIELDS: List[str] = []
    CONSTRAINTS: Dict[str, Dict[str, Any]] = {}
    ENTITY = ""
    #: Fields accepted as input but never written to the store or returned.
    SENSITIVE_FIELDS: tuple = ()

    def __init__(self, **values: Any) -> None:
        self.id = values.get("id")
        for name in self.FIELDS:
            setattr(self, name, values.get(name))

    @classmethod
    def from_dict(cls, data: Dict[str, Any] | None) -> "BaseModel":
        return cls(**(data or {}))

    def to_dict(self) -> Dict[str, Any]:
        out = {name: getattr(self, name, None) for name in self.FIELDS}
        out["id"] = self.id
        return out


class ProductCoreRecord(BaseModel):
    ENTITY = "product_core"
    FIELDS = [
        "question",
        "answer_text",
        "citation_file",
        "citation_location",
        "authority_label",
        "formula_id",
        "source_text",
    ]
    question: str
    answer_text: str
    citation_file: str
    citation_location: str
    authority_label: str
    formula_id: str
    source_text: str
    CONSTRAINTS = {
        "question": {"required": True},
        "answer_text": {"required": True},
        "citation_file": {"required": True},
        "authority_label": {
            "required": True,
            "allowed_values": [
                "Certified",
                "Your documents",
                "Your formula",
                "Your procedure",
            ],
        },
        "formula_id": {"allowed_values": FORMULA_IDS},
    }


class AuditRecord(BaseModel):
    ENTITY = "audit"
    FIELDS = ["event", "category", "resource_type", "resource_id", "details"]
    event: str
    category: str
    resource_type: str
    resource_id: str
    details: str
    CONSTRAINTS = {
        "event": {"required": True},
        "category": {
            "required": True,
            "allowed_values": ["auth", "data_access", "system", "admin"],
        },
    }


class AuthRecord(BaseModel):
    ENTITY = "auth"
    FIELDS = ["api_key", "principal", "owner"]
    SENSITIVE_FIELDS = ("api_key",)
    api_key: str
    principal: str
    owner: str
    CONSTRAINTS = {
        "principal": {"required": True},
    }


class CodeRecord(BaseModel):
    ENTITY = "code"
    FIELDS = ["source", "language", "operation"]
    source: str
    language: str
    operation: str
    CONSTRAINTS = {
        "source": {"required": True},
        "language": {"allowed_values": ["python", "javascript"]},
        "operation": {"allowed_values": ["analyze", "execute"]},
    }


class ConfigRecord(BaseModel):
    ENTITY = "config"
    FIELDS = ["block", "key", "value", "scope"]
    block: str
    key: str
    value: str
    scope: str
    CONSTRAINTS = {
        "block": {"required": True},
        "scope": {"allowed_values": ["platform", "tenant", "block"]},
    }


class DatabaseRecord(BaseModel):
    ENTITY = "database"
    FIELDS = ["statement", "table_name"]
    statement: str
    table_name: str
    CONSTRAINTS = {"statement": {"required": True}}


class EmailRecord(BaseModel):
    ENTITY = "email"
    FIELDS = ["to", "subject", "body"]
    to: str
    subject: str
    body: str
    CONSTRAINTS = {
        "to": {"required": True, "format": "email"},
        "subject": {"required": True},
    }


class ImageRecord(BaseModel):
    ENTITY = "image"
    FIELDS = ["file_path", "operation"]
    file_path: str
    operation: str
    CONSTRAINTS = {
        "operation": {
            "required": True,
            "allowed_values": ["metadata", "analyze", "extract_text"],
        }
    }


class NotificationRecord(BaseModel):
    ENTITY = "notification"
    FIELDS = ["channel", "message", "recipient"]
    channel: str
    message: str
    recipient: str
    CONSTRAINTS = {
        "channel": {
            "required": True,
            "allowed_values": ["webhook", "email", "mcp", "smtp", "slack"],
        },
        "message": {"required": True},
        "recipient": {"format": "email"},
    }


class WebhookRecord(BaseModel):
    ENTITY = "webhook"
    FIELDS = ["name", "url", "event", "payload"]
    name: str
    url: str
    event: str
    payload: str
    CONSTRAINTS = {
        "name": {"required": True},
    }


MODELS: Dict[str, type] = {
    "product_core": ProductCoreRecord,
    "audit": AuditRecord,
    "auth": AuthRecord,
    "code": CodeRecord,
    "config": ConfigRecord,
    "database": DatabaseRecord,
    "email": EmailRecord,
    "image": ImageRecord,
    "notification": NotificationRecord,
    "webhook": WebhookRecord,
}


def model_for(capability_id: str):
    return MODELS.get(str(capability_id or ""))
