"""Baseline schema: one table per capability, each tenant-scoped.

Revision ID: 0001_baseline
Revises:
"""

from alembic import op
import sqlalchemy as sa

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None


def _table(name: str) -> None:
    op.create_table(
        name,
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("data", sa.Text(), nullable=False),
    )
    op.create_index("ix_%s_tenant_id" % name, name, ["tenant_id"])


def upgrade() -> None:
    op.create_table(
        "product_core",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("data", sa.Text(), nullable=False),
    )
    op.create_index("ix_product_core_tenant_id", "product_core", ["tenant_id"])
    op.create_table(
        "audit",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("data", sa.Text(), nullable=False),
    )
    op.create_index("ix_audit_tenant_id", "audit", ["tenant_id"])
    op.create_table(
        "auth",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("data", sa.Text(), nullable=False),
    )
    op.create_index("ix_auth_tenant_id", "auth", ["tenant_id"])
    op.create_table(
        "code",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("data", sa.Text(), nullable=False),
    )
    op.create_index("ix_code_tenant_id", "code", ["tenant_id"])
    op.create_table(
        "config",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("data", sa.Text(), nullable=False),
    )
    op.create_index("ix_config_tenant_id", "config", ["tenant_id"])
    op.create_table(
        "database",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("data", sa.Text(), nullable=False),
    )
    op.create_index("ix_database_tenant_id", "database", ["tenant_id"])
    op.create_table(
        "email",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("data", sa.Text(), nullable=False),
    )
    op.create_index("ix_email_tenant_id", "email", ["tenant_id"])
    op.create_table(
        "image",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("data", sa.Text(), nullable=False),
    )
    op.create_index("ix_image_tenant_id", "image", ["tenant_id"])
    op.create_table(
        "notification",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("data", sa.Text(), nullable=False),
    )
    op.create_index("ix_notification_tenant_id", "notification", ["tenant_id"])
    op.create_table(
        "webhook",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("data", sa.Text(), nullable=False),
    )
    op.create_index("ix_webhook_tenant_id", "webhook", ["tenant_id"])
    op.create_table(
        "work_queue",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("data", sa.Text(), nullable=False),
    )
    op.create_index("ix_work_queue_tenant_id", "work_queue", ["tenant_id"])
    op.create_table(
        "idempotency",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("data", sa.Text(), nullable=False),
    )
    op.create_index("ix_idempotency_tenant_id", "idempotency", ["tenant_id"])


def downgrade() -> None:
    for name in (
        "idempotency",
        "work_queue",
        "webhook",
        "notification",
        "image",
        "email",
        "database",
        "config",
        "code",
        "auth",
        "audit",
        "product_core",
    ):
        op.drop_index("ix_%s_tenant_id" % name, table_name=name)
        op.drop_table(name)
