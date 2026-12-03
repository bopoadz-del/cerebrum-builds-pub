"""Billing carries the platform currency and certificate count (v4).

The platform's billing record is an internal certificate ledger figure: the
currency is the declared platform currency and the number of certificates
billed is measured, so both are stored with the record.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0004_billing_certificate_ledger"
down_revision = "0003_settings_actor_role"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("billing", sa.Column("currency", sa.Text))
    op.add_column("billing", sa.Column("certificates_billed", sa.Integer))


def downgrade() -> None:
    with op.batch_alter_table("billing") as batch:
        batch.drop_column("certificates_billed")
        batch.drop_column("currency")
