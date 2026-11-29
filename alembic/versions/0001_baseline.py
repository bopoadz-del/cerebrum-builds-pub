"""Baseline schema: one table per capability entity.

Revision ID: 0001_baseline
Revises:
Create Date: 2026-11-29
"""
from alembic import op
import sqlalchemy as sa

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None


def _columns():
    """Fresh Column objects per table: SQLAlchemy attaches them to a Table."""
    return (
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False, index=True),
        sa.Column("reference", sa.String(255), nullable=True),
        sa.Column("status", sa.String(32), nullable=True),
        sa.Column("data", sa.Text(), nullable=True),
        sa.Column("created_at", sa.String(40), nullable=True),
        sa.Column("updated_at", sa.String(40), nullable=True),
    )


def upgrade() -> None:
    op.create_table("subcontractor_profiles_and_service_menu", *_columns())
    op.create_table("suburb_coverage_and_availability", *_columns())
    op.create_table("booking_search_and_lifecycle", *_columns())
    op.create_table("escrow_payments_and_commission_split", *_columns())
    op.create_table("compliance_certification_and_audit", *_columns())
    op.create_table("disputes_cases_and_customer_blocking", *_columns())
    op.create_table("notifications_and_integrations", *_columns())
    op.create_table("admin_dashboard_and_roles", *_columns())
    op.create_table("audit", *_columns())
    op.create_table("audit_chain", *_columns())
    op.create_table("code", *_columns())
    op.create_table("config", *_columns())
    op.create_table("dashboard", *_columns())
    op.create_table("email", *_columns())
    op.create_table("google_drive", *_columns())
    op.create_table("insurance", *_columns())
    op.create_table("payment_escrow", *_columns())
    op.create_table("review", *_columns())
    op.create_table("search", *_columns())
    op.create_table("version", *_columns())
    op.create_table("local_drive", *_columns())
    op.create_table("webhook", *_columns())


def downgrade() -> None:
    op.drop_table("webhook")
    op.drop_table("local_drive")
    op.drop_table("version")
    op.drop_table("search")
    op.drop_table("review")
    op.drop_table("payment_escrow")
    op.drop_table("insurance")
    op.drop_table("google_drive")
    op.drop_table("email")
    op.drop_table("dashboard")
    op.drop_table("config")
    op.drop_table("code")
    op.drop_table("audit_chain")
    op.drop_table("audit")
    op.drop_table("admin_dashboard_and_roles")
    op.drop_table("notifications_and_integrations")
    op.drop_table("disputes_cases_and_customer_blocking")
    op.drop_table("compliance_certification_and_audit")
    op.drop_table("escrow_payments_and_commission_split")
    op.drop_table("booking_search_and_lifecycle")
    op.drop_table("suburb_coverage_and_availability")
    op.drop_table("subcontractor_profiles_and_service_menu")
