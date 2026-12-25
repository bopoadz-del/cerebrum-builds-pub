"""Database schema for the Building Maintenance Platform.

Every table is kept by SQLAlchemy Core in the product's one store.  Money is
stored as exact decimal text and converted with Decimal at every boundary.
"""
from __future__ import annotations

from sqlalchemy import Boolean, Column, Integer, MetaData, String, Table, Text, UniqueConstraint

metadata = MetaData()


def _t(name: str, *cols: Column, **kw) -> Table:
    return Table(name, metadata, *cols, **kw)


tenants = _t(
    "tenants",
    Column("id", String(64), primary_key=True),
    Column("name", String(255), nullable=False),
    Column("created_at", String(40), nullable=False),
    Column("created_by", String(64)),
)

user_profiles = _t(
    "user_profiles",
    Column("id", String(64), primary_key=True),
    Column("tenant_id", String(64), nullable=False, index=True),
    Column("email", String(254), nullable=False),
    Column("name", String(255), nullable=False),
    Column("role", String(64), nullable=False),
    Column("owner_id", String(64)),
    Column("contractor_id", String(64)),
    Column("blocked", Boolean, nullable=False, default=False),
    Column("created_at", String(40), nullable=False),
    Column("created_by", String(64)),
    UniqueConstraint("email", name="uq_user_profiles_email"),
)

owners = _t(
    "owners",
    Column("id", String(64), primary_key=True),
    Column("tenant_id", String(64), nullable=False, index=True),
    Column("name", String(255), nullable=False),
    Column("contact_email", String(254), nullable=False),
    Column("phone", String(80)),
    Column("trn", String(80)),
    Column("billing_address", Text),
    Column("active", Boolean, nullable=False, default=True),
    Column("created_at", String(40), nullable=False),
    Column("updated_at", String(40)),
    Column("created_by", String(64)),
)

buildings = _t(
    "buildings",
    Column("id", String(64), primary_key=True),
    Column("tenant_id", String(64), nullable=False, index=True),
    Column("owner_id", String(64), nullable=False, index=True),
    Column("name", String(255), nullable=False),
    Column("code", String(120), nullable=False),
    Column("address", Text, nullable=False),
    Column("units", Integer),
    Column("floors", Integer),
    Column("active", Boolean, nullable=False, default=True),
    Column("created_at", String(40), nullable=False),
    Column("updated_at", String(40)),
    Column("created_by", String(64)),
    UniqueConstraint("tenant_id", "code", name="uq_building_code"),
)

assets = _t(
    "assets",
    Column("id", String(64), primary_key=True),
    Column("tenant_id", String(64), nullable=False, index=True),
    Column("building_id", String(64), nullable=False, index=True),
    Column("name", String(255), nullable=False),
    Column("kind", String(120), nullable=False),
    Column("serial", String(120)),
    Column("installed_on", String(20)),
    Column("active", Boolean, nullable=False, default=True),
    Column("created_at", String(40), nullable=False),
    Column("updated_at", String(40)),
    Column("created_by", String(64)),
)

contractors = _t(
    "contractors",
    Column("id", String(64), primary_key=True),
    Column("tenant_id", String(64), nullable=False, index=True),
    Column("name", String(255), nullable=False),
    Column("contact_email", String(254), nullable=False),
    Column("phone", String(80)),
    Column("trade_licence_no", String(120), nullable=False),
    Column("active", Boolean, nullable=False, default=True),
    Column("created_at", String(40), nullable=False),
    Column("updated_at", String(40)),
    Column("created_by", String(64)),
)

contractor_covers = _t(
    "contractor_covers",
    Column("id", String(64), primary_key=True),
    Column("tenant_id", String(64), nullable=False, index=True),
    Column("contractor_id", String(64), nullable=False, index=True),
    Column("kind", String(160), nullable=False),
    Column("issuer", String(255), nullable=False),
    Column("number", String(160), nullable=False),
    Column("insured", String(255), nullable=False),
    Column("sum", String(40)),
    Column("currency", String(12)),
    Column("valid_from", String(20), nullable=False),
    Column("valid_to", String(20), nullable=False),
    Column("file_id", String(64)),
    Column("active", Boolean, nullable=False, default=True),
    Column("withdrawn_from", String(20)),
    Column("withdrawn_reason", Text),
    Column("created_at", String(40), nullable=False),
    Column("updated_at", String(40)),
    Column("created_by", String(64)),
)

required_covers = _t(
    "required_covers",
    Column("id", String(64), primary_key=True),
    Column("tenant_id", String(64), nullable=False, index=True),
    Column("contractor_id", String(64), nullable=False, index=True),
    Column("kind", String(160), nullable=False),
    Column("min_sum", String(40), nullable=False),
    Column("currency", String(12), nullable=False),
    Column("insured_name", String(255)),
    Column("created_at", String(40), nullable=False),
    Column("created_by", String(64)),
)

work_orders = _t(
    "work_orders",
    Column("id", String(64), primary_key=True),
    Column("tenant_id", String(64), nullable=False, index=True),
    Column("building_id", String(64), nullable=False, index=True),
    Column("owner_id", String(64), nullable=False, index=True),
    Column("work_order_no", String(120), nullable=False),
    Column("title", String(255), nullable=False),
    Column("description", Text, nullable=False),
    Column("priority", String(20), nullable=False),
    Column("status", String(32), nullable=False),
    Column("reported_on", String(20), nullable=False),
    Column("assigned_user_id", String(64)),
    Column("assigned_contractor_id", String(64)),
    Column("assigned_at", String(40)),
    Column("completion_note", Text),
    Column("cancelled_reason", Text),
    Column("created_at", String(40), nullable=False),
    Column("updated_at", String(40)),
    Column("created_by", String(64)),
    Column("closed_at", String(40)),
    UniqueConstraint("tenant_id", "work_order_no", name="uq_work_order_no"),
)

work_order_files = _t(
    "work_order_files",
    Column("id", String(64), primary_key=True),
    Column("tenant_id", String(64), nullable=False, index=True),
    Column("work_order_id", String(64), index=True),
    Column("resource_type", String(40), nullable=False, default="work_order"),
    Column("resource_id", String(64)),
    Column("owner_id", String(64)),
    Column("kind", String(40), nullable=False),
    Column("filename", String(255), nullable=False),
    Column("content_type", String(120)),
    Column("size", Integer, nullable=False),
    Column("sha256", String(64), nullable=False),
    Column("storage_path", Text, nullable=False),
    Column("note", Text),
    Column("uploaded_at", String(40), nullable=False),
    Column("uploaded_by", String(64)),
    Column("duplicate_sha256", Boolean, nullable=False, default=False),
    Column("out_of_date", Boolean, nullable=False, default=False),
    Column("used_before", Boolean, nullable=False, default=False),
    Column("active", Boolean, nullable=False, default=True),
)

work_order_history = _t(
    "work_order_history",
    Column("id", String(64), primary_key=True),
    Column("tenant_id", String(64), nullable=False, index=True),
    Column("work_order_id", String(64), nullable=False, index=True),
    Column("action", String(80), nullable=False),
    Column("from_status", String(32)),
    Column("to_status", String(32)),
    Column("note", Text),
    Column("reason", Text),
    Column("actor_id", String(64)),
    Column("created_at", String(40), nullable=False),
)

parts = _t(
    "parts",
    Column("id", String(64), primary_key=True),
    Column("tenant_id", String(64), nullable=False, index=True),
    Column("code", String(120), nullable=False),
    Column("name", String(255), nullable=False),
    Column("unit", String(40), nullable=False),
    Column("active", Boolean, nullable=False, default=True),
    Column("created_at", String(40), nullable=False),
    Column("updated_at", String(40)),
    Column("created_by", String(64)),
    UniqueConstraint("tenant_id", "code", name="uq_part_code"),
)

stores = _t(
    "stores",
    Column("id", String(64), primary_key=True),
    Column("tenant_id", String(64), nullable=False, index=True),
    Column("name", String(255), nullable=False),
    Column("code", String(120), nullable=False),
    Column("active", Boolean, nullable=False, default=True),
    Column("created_at", String(40), nullable=False),
    Column("updated_at", String(40)),
    Column("created_by", String(64)),
    UniqueConstraint("tenant_id", "code", name="uq_store_code"),
)

stock_levels = _t(
    "stock_levels",
    Column("id", String(64), primary_key=True),
    Column("tenant_id", String(64), nullable=False, index=True),
    Column("part_id", String(64), nullable=False, index=True),
    Column("store_id", String(64), nullable=False, index=True),
    Column("on_hand", Integer, nullable=False, default=0),
    Column("reorder_point", Integer, nullable=False, default=0),
    Column("safety_stock", Integer, nullable=False, default=0),
    Column("last_count", Integer),
    Column("current_count", Integer),
    Column("last_movement_at", String(40)),
    Column("low_notified", Boolean, nullable=False, default=False),
    Column("created_at", String(40), nullable=False),
    Column("updated_at", String(40)),
    UniqueConstraint("tenant_id", "part_id", "store_id", name="uq_stock_level"),
)

stock_movements = _t(
    "stock_movements",
    Column("id", String(64), primary_key=True),
    Column("tenant_id", String(64), nullable=False, index=True),
    Column("part_id", String(64), nullable=False, index=True),
    Column("store_id", String(64), nullable=False, index=True),
    Column("work_order_id", String(64), index=True),
    Column("kind", String(32), nullable=False),
    Column("quantity", Integer, nullable=False),
    Column("reason", Text),
    Column("actor_id", String(64)),
    Column("created_at", String(40), nullable=False),
)

import_mappings = _t(
    "import_mappings",
    Column("id", String(64), primary_key=True),
    Column("tenant_id", String(64), nullable=False, index=True),
    Column("name", String(255), nullable=False),
    Column("source", String(120), nullable=False),
    Column("columns_json", Text, nullable=False),
    Column("created_at", String(40), nullable=False),
    Column("created_by", String(64)),
)

import_batches = _t(
    "import_batches",
    Column("id", String(64), primary_key=True),
    Column("tenant_id", String(64), nullable=False, index=True),
    Column("kind", String(20), nullable=False),
    Column("source", String(120), nullable=False),
    Column("filename", String(255), nullable=False),
    Column("sha256", String(64), nullable=False),
    Column("mapping_id", String(64)),
    Column("columns_json", Text, nullable=False),
    Column("idempotency_key", String(120)),
    Column("accepted_rows", Integer, nullable=False, default=0),
    Column("refused_rows_json", Text, nullable=False, default="[]"),
    Column("rows_left_out_json", Text, nullable=False, default="[]"),
    Column("budget_id", String(64)),
    Column("created_at", String(40), nullable=False),
    Column("created_by", String(64)),
)

cost_entries = _t(
    "cost_entries",
    Column("id", String(64), primary_key=True),
    Column("tenant_id", String(64), nullable=False, index=True),
    Column("batch_id", String(64), nullable=False, index=True),
    Column("row_number", Integer, nullable=False),
    Column("building_code", String(120), nullable=False),
    Column("building_id", String(64)),
    Column("cost_code", String(120), nullable=False),
    Column("period", String(20), nullable=False),
    Column("amount", String(40), nullable=False),
    Column("currency", String(12), nullable=False),
    Column("active", Boolean, nullable=False, default=True),
    Column("created_at", String(40), nullable=False),
    Column("updated_at", String(40)),
)

budget_meta = _t(
    "budget_meta",
    Column("id", String(64), primary_key=True),
    Column("tenant_id", String(64), nullable=False, index=True),
    Column("version", Integer, nullable=False),
    Column("status", String(20), nullable=False, default="draft"),
    Column("replaces_version", Integer),
    Column("replaces_budget_id", String(64)),
    Column("drafter_id", String(64), nullable=False),
    Column("approver_id", String(64)),
    Column("approval_note", Text),
    Column("source", String(120)),
    Column("filename", String(255)),
    Column("sha256", String(64)),
    Column("batch_id", String(64)),
    Column("created_at", String(40), nullable=False),
    Column("locked_at", String(40)),
    Column("created_by", String(64)),
)

budget_lines = _t(
    "budget_lines",
    Column("id", String(64), primary_key=True),
    Column("tenant_id", String(64), nullable=False, index=True),
    Column("budget_id", String(64), nullable=False, index=True),
    Column("row_number", Integer, nullable=False),
    Column("building_code", String(120), nullable=False),
    Column("building_id", String(64)),
    Column("cost_code", String(120), nullable=False),
    Column("period", String(20), nullable=False),
    Column("amount", String(40), nullable=False),
    Column("currency", String(12), nullable=False),
    Column("active", Boolean, nullable=False, default=True),
    Column("created_at", String(40), nullable=False),
    Column("updated_at", String(40)),
)

budget_commitments = _t(
    "budget_commitments",
    Column("id", String(64), primary_key=True),
    Column("tenant_id", String(64), nullable=False, index=True),
    Column("building_id", String(64), nullable=False, index=True),
    Column("cost_code", String(120), nullable=False),
    Column("period", String(20), nullable=False),
    Column("amount", String(40), nullable=False),
    Column("currency", String(12), nullable=False),
    Column("commitment_ref", String(120), nullable=False),
    Column("idempotency_key", String(120)),
    Column("created_at", String(40), nullable=False),
    Column("created_by", String(64)),
    UniqueConstraint("tenant_id", "commitment_ref", name="uq_commitment_ref"),
)

invoices = _t(
    "invoices",
    Column("id", String(64), primary_key=True),
    Column("tenant_id", String(64), nullable=False, index=True),
    Column("owner_id", String(64), nullable=False, index=True),
    Column("building_id", String(64)),
    Column("invoice_no", String(120), nullable=False),
    Column("period_start", String(20), nullable=False),
    Column("period_end", String(20), nullable=False),
    Column("status", String(24), nullable=False, default="draft"),
    Column("currency", String(12), nullable=False),
    Column("tax_rate", String(24)),
    Column("subtotal", String(40), nullable=False),
    Column("vat", String(40), nullable=False),
    Column("total", String(40), nullable=False),
    Column("credit_note_for", String(64)),
    Column("cancelled_reason", Text),
    Column("document_version", Integer, nullable=False, default=0),
    Column("latest_pdf_file_id", String(64)),
    Column("latest_xlsx_file_id", String(64)),
    Column("issued_at", String(40)),
    Column("created_at", String(40), nullable=False),
    Column("updated_at", String(40)),
    Column("created_by", String(64)),
    UniqueConstraint("tenant_id", "invoice_no", name="uq_invoice_no"),
)

invoice_lines = _t(
    "invoice_lines",
    Column("id", String(64), primary_key=True),
    Column("tenant_id", String(64), nullable=False, index=True),
    Column("invoice_id", String(64), nullable=False, index=True),
    Column("line_description", Text, nullable=False),
    Column("line_amount", String(40), nullable=False),
    Column("row_order", Integer, nullable=False, default=1),
)

invoice_versions = _t(
    "invoice_versions",
    Column("id", String(64), primary_key=True),
    Column("tenant_id", String(64), nullable=False, index=True),
    Column("invoice_id", String(64), nullable=False, index=True),
    Column("version", Integer, nullable=False),
    Column("pdf_file_id", String(64)),
    Column("xlsx_file_id", String(64)),
    Column("note", Text),
    Column("created_at", String(40), nullable=False),
    Column("created_by", String(64)),
)

reports = _t(
    "reports",
    Column("id", String(64), primary_key=True),
    Column("tenant_id", String(64), nullable=False, index=True),
    Column("owner_id", String(64), nullable=False, index=True),
    Column("period", String(20), nullable=False),
    Column("pdf_file_id", String(64)),
    Column("xlsx_file_id", String(64)),
    Column("status", String(24), nullable=False, default="ready"),
    Column("email_status", String(24), nullable=False, default="queued"),
    Column("email_error", Text),
    Column("created_at", String(40), nullable=False),
    Column("created_by", String(64)),
)

notifications = _t(
    "notifications",
    Column("id", String(64), primary_key=True),
    Column("tenant_id", String(64), nullable=False, index=True),
    Column("recipient_user_id", String(64), index=True),
    Column("recipient_email", String(254), nullable=False),
    Column("owner_id", String(64), index=True),
    Column("kind", String(64), nullable=False),
    Column("subject", String(255), nullable=False),
    Column("body", Text, nullable=False),
    Column("attachments_json", Text, nullable=False, default="[]"),
    Column("channel", String(32)),
    Column("status", String(24), nullable=False, default="queued"),
    Column("sent", Boolean, nullable=False, default=False),
    Column("message_id", String(255)),
    Column("error", Text),
    Column("attempts", Integer, nullable=False, default=0),
    Column("dedupe_key", String(255)),
    Column("idempotency_key", String(120)),
    Column("created_at", String(40), nullable=False),
    Column("updated_at", String(40)),
    Column("sent_at", String(40)),
    UniqueConstraint("tenant_id", "dedupe_key", name="uq_notification_dedupe"),
)

idempotency_keys = _t(
    "idempotency_keys",
    Column("id", String(64), primary_key=True),
    Column("tenant_id", String(64), nullable=False, index=True),
    Column("scope", String(120), nullable=False),
    Column("key", String(160), nullable=False),
    Column("response_json", Text, nullable=False),
    Column("created_at", String(40), nullable=False),
    UniqueConstraint("tenant_id", "scope", "key", name="uq_idempotency_key"),
)

correction_versions = _t(
    "correction_versions",
    Column("id", String(64), primary_key=True),
    Column("tenant_id", String(64), nullable=False, index=True),
    Column("resource_type", String(48), nullable=False),
    Column("resource_id", String(64), nullable=False, index=True),
    Column("field_name", String(64), nullable=False),
    Column("old_value", Text),
    Column("new_value", Text),
    Column("reason", Text, nullable=False),
    Column("corrected_by", String(64), nullable=False),
    Column("corrected_at", String(40), nullable=False),
)


def all_tables():
    return metadata
