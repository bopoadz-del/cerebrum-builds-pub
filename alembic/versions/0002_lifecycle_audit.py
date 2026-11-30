"""Lifecycle audit table (the Factory's v2 revision).

Kept as its own revision so the v1 -> v2 transition is exercised on a
populated database.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002_lifecycle_audit"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "lifecycle_audit",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("entity", sa.Text(), nullable=True),
        sa.Column("record_id", sa.Integer(), nullable=True),
        sa.Column("action", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=True),
    )
    op.create_index("ix_lifecycle_audit_tenant", "lifecycle_audit", ["tenant_id"])


def downgrade() -> None:
    op.drop_index("ix_lifecycle_audit_tenant", table_name="lifecycle_audit")
    op.drop_table("lifecycle_audit")
