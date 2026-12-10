"""0001_baseline: one table per capability, each with a tenant_id."""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None


def _table(name):
    op.create_table(
        name,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tenant_id", sa.Text, nullable=False, server_default="local"),
        sa.Column("payload", sa.Text, nullable=False, server_default="{}"),
        sa.Column("created_at", sa.Text),
        sa.Column("updated_at", sa.Text),
    )


def upgrade():
    _table("project_site_register")
    _table("defects_site_qa_log")
    _table("document_qa_grounded")
    _table("team_accounts_login")
    _table("change_audit_trail")
    _table("upload_file_storage")
    _table("simple_site_alerts")
    _table("billing")
    _table("bim")
    _table("bim_extractor")
    _table("boq_processor")
    _table("code")
    _table("construction")
    _table("construction_advisor")
    _table("construction_v2")
    _table("dashboard")
    _table("drawing_qto")
    _table("email")
    _table("formula_executor")
    _table("historical_benchmark")
    _table("image")
    _table("jetson_gateway")
    _table("learning_engine")
    _table("microsoft_365")
    _table("ocr")
    _table("pdf")
    _table("primavera_parser")
    _table("project_reasoner")
    _table("recommendation_template")
    _table("smart_orchestrator")
    _table("spec_analyzer")
    _table("sympy_reasoning")
    _table("team")
    _table("local_drive")
    op.create_table("work_queue",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("capability_id", sa.Text, nullable=False),
        sa.Column("payload", sa.Text, nullable=False, server_default="{}"),
        sa.Column("status", sa.Text, nullable=False, server_default="pending"),
        sa.Column("result", sa.Text),
        sa.Column("idempotency_key", sa.Text),
        sa.Column("tenant_id", sa.Text, nullable=False, server_default="local"),
        sa.Column("created_at", sa.Text),
        sa.Column("updated_at", sa.Text),
    )
    op.create_table("idempotency",
        sa.Column("key", sa.Text, primary_key=True),
        sa.Column("entity", sa.Text, nullable=False),
        sa.Column("record_id", sa.Integer, nullable=False),
        sa.Column("created_at", sa.Text),
    )


def downgrade():
    op.drop_table("local_drive")
    op.drop_table("team")
    op.drop_table("sympy_reasoning")
    op.drop_table("spec_analyzer")
    op.drop_table("smart_orchestrator")
    op.drop_table("recommendation_template")
    op.drop_table("project_reasoner")
    op.drop_table("primavera_parser")
    op.drop_table("pdf")
    op.drop_table("ocr")
    op.drop_table("microsoft_365")
    op.drop_table("learning_engine")
    op.drop_table("jetson_gateway")
    op.drop_table("image")
    op.drop_table("historical_benchmark")
    op.drop_table("formula_executor")
    op.drop_table("email")
    op.drop_table("drawing_qto")
    op.drop_table("dashboard")
    op.drop_table("construction_v2")
    op.drop_table("construction_advisor")
    op.drop_table("construction")
    op.drop_table("code")
    op.drop_table("boq_processor")
    op.drop_table("bim_extractor")
    op.drop_table("bim")
    op.drop_table("billing")
    op.drop_table("simple_site_alerts")
    op.drop_table("upload_file_storage")
    op.drop_table("change_audit_trail")
    op.drop_table("team_accounts_login")
    op.drop_table("document_qa_grounded")
    op.drop_table("defects_site_qa_log")
    op.drop_table("project_site_register")
    op.drop_table("idempotency")
    op.drop_table("work_queue")
