"""baseline: one table per capability, plus the queue substrate

Revision ID: 0001_baseline
Revises:
Create Date: 2026-12-04
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None


def _base(table: str) -> None:
    op.create_table(
        table,
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(length=64), nullable=False, index=True),
    )


def _add(table: str, columns) -> None:
    for column in columns:
        op.add_column(table, column)


def upgrade() -> None:
    _base("add_stock_item")
    _add(
        "add_stock_item",
        [
            sa.Column("name", sa.String(length=255), nullable=True),
            sa.Column("quantity", sa.Integer(), nullable=True),
            sa.Column("reorder_level", sa.Integer(), nullable=True),
        ],
    )

    _base("update_item_quantity")
    _add(
        "update_item_quantity",
        [
            sa.Column("name", sa.String(length=255), nullable=True),
            sa.Column("quantity", sa.Integer(), nullable=True),
        ],
    )

    _base("low_stock_list")
    _add(
        "low_stock_list",
        [
            sa.Column("as_of", sa.String(length=64), nullable=True),
            sa.Column("max_items", sa.Integer(), nullable=True),
        ],
    )

    _base("local_stock_store")
    _add(
        "local_stock_store",
        [
            sa.Column("name", sa.String(length=255), nullable=True),
            sa.Column("quantity", sa.Integer(), nullable=True),
            sa.Column("reorder_level", sa.Integer(), nullable=True),
        ],
    )

    _base("audit")
    _add(
        "audit",
        [
            sa.Column("action", sa.String(length=64), nullable=True),
            sa.Column("event", sa.String(length=255), nullable=True),
            sa.Column("resource_type", sa.String(length=128), nullable=True),
            sa.Column("details", sa.Text(), nullable=True),
        ],
    )

    _base("work_queue")
    _add(
        "work_queue",
        [
            sa.Column("capability_id", sa.String(length=64), nullable=True),
            sa.Column("payload", sa.Text(), nullable=True),
            sa.Column("status", sa.String(length=32), nullable=True),
            sa.Column("result", sa.Text(), nullable=True),
            sa.Column("idempotency_key", sa.String(length=128), nullable=True),
            sa.Column("created_at", sa.String(length=40), nullable=True),
            sa.Column("updated_at", sa.String(length=40), nullable=True),
        ],
    )

    _base("idempotency")
    _add(
        "idempotency",
        [
            sa.Column("key", sa.String(length=128), nullable=True),
            sa.Column("entity", sa.String(length=64), nullable=True),
            sa.Column("record_id", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.String(length=40), nullable=True),
        ],
    )


def downgrade() -> None:
    for table in (
        "idempotency",
        "work_queue",
        "audit",
        "local_stock_store",
        "low_stock_list",
        "update_item_quantity",
        "add_stock_item",
    ):
        op.drop_table(table)
