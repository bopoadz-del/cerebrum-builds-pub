"""Claim pool operation: distinguish an offer from an acceptance.

Revision ID: 0003_claim_operation
Revises: 0002_lifecycle_audit

The optional claim-pool capability records whether a row is a pool offer or
a contractor's acceptance of one. The column is additive and nullable, so
existing rows keep their meaning as offers.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003_claim_operation"
down_revision = "0002_lifecycle_audit"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "claim_pool_mode_optional",
        sa.Column("operation", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    # SQLite refuses a bare ALTER TABLE DROP COLUMN on older engines; batch
    # mode rebuilds the table so up/down works on both backends.
    with op.batch_alter_table("claim_pool_mode_optional") as batch:
        batch.drop_column("operation")
