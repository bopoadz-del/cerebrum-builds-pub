"""Lifecycle audit table (data-lifecycle grade)."""

from alembic import op
import sqlalchemy as sa

revision = "0002_lifecycle_audit"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "lifecycle_audit",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(), nullable=False),
        sa.Column("event", sa.String()),
        sa.Column("created_at", sa.String()),
    )


def downgrade() -> None:
    op.drop_table("lifecycle_audit")
