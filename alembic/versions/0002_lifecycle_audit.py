"""Lifecycle audit table (v2).

Rows here record schema lifecycle operations; the domain audit capability
keeps its own entity. Nothing in v1 creates this table, so the v1 -> v2
transition over populated data is real.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0002_lifecycle_audit"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "lifecycle_audit",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text, nullable=False, index=True),
        sa.Column("created_at", sa.Text),
        sa.Column("action", sa.Text),
        sa.Column("entity", sa.Text),
        sa.Column("record_id", sa.Integer),
        sa.Column("detail", sa.Text),
    )


def downgrade() -> None:
    op.drop_table("lifecycle_audit")
