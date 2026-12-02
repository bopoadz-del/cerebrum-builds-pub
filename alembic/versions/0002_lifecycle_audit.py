"""Lifecycle audit table (backup / restore / prune events).

Revision ID: 0002_lifecycle_audit
Revises: 0001_baseline
Create Date: 2026-12-02
"""

from alembic import op
import sqlalchemy as sa

revision = "0002_lifecycle_audit"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None

AUDIT = "lifecycle_audit"


def upgrade() -> None:
    op.create_table(
        AUDIT,
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("entity", sa.Text(), nullable=True),
        sa.Column("operation", sa.Text(), nullable=True),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_table(AUDIT)
