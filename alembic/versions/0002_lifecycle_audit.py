"""Lifecycle audit table.

Revision ID: 0002_lifecycle_audit
Revises: 0001_baseline
Create Date: 2026-11-29
"""
from alembic import op
import sqlalchemy as sa

revision = "0002_lifecycle_audit"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "lifecycle_audit",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False, index=True),
        sa.Column("action", sa.String(64), nullable=True),
        sa.Column("entity", sa.String(128), nullable=True),
        sa.Column("record_id", sa.String(64), nullable=True),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column("created_at", sa.String(40), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("lifecycle_audit")
