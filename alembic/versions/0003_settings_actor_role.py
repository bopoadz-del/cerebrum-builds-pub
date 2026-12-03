"""Commercial settings carry the acting role (v3).

A settings version is an edit by a named platform role; the role is stored
with the figures so the version trail names who configured the contract.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0003_settings_actor_role"
down_revision = "0002_lifecycle_audit"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "commercial_settings_control",
        sa.Column("actor_role", sa.Text),
    )


def downgrade() -> None:
    with op.batch_alter_table("commercial_settings_control") as batch:
        batch.drop_column("actor_role")
