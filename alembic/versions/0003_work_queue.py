"""Durable work queue and idempotency ledger.

Revises 0002_lifecycle_audit. The queue rows carry the tenant that
enqueued them so processing runs as that tenant, never as the caller.
"""

from alembic import op
import sqlalchemy as sa

revision = "0003_work_queue"
down_revision = "0002_lifecycle_audit"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "work_queue",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("idempotency_key", sa.String(), unique=True, nullable=True),
        sa.Column("capability_id", sa.String(), nullable=False),
        sa.Column("entity", sa.String()),
        sa.Column("record_id", sa.String()),
        sa.Column("tenant_id", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("payload", sa.Text()),
        sa.Column("result", sa.Text()),
        sa.Column("created_at", sa.String()),
        sa.Column("updated_at", sa.String()),
    )


def downgrade() -> None:
    op.drop_table("work_queue")
