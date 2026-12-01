"""Baseline schema: one table per capability entity, each tenant-scoped."""

from alembic import op
import sqlalchemy as sa

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None

COLUMNS = {}


def upgrade() -> None:
    op.create_table(
        'payment_certificate_lifecycle',
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text, nullable=False),
        sa.Column('reference', sa.Text),
        sa.Column('status', sa.Text),
        sa.Column('certificate_number', sa.Text),
        sa.Column('measured_value', sa.Float),
        sa.Column('assessed_value', sa.Float),
        sa.Column('previously_certified', sa.Float),
        sa.Column('deductions', sa.Float),
        sa.Column('retention_amount', sa.Float),
        sa.Column('delay_damages_amount', sa.Float),
        sa.Column('net_amount_due', sa.Float),
        sa.Column('certificate_status', sa.Text),
    )
    op.create_table(
        'retention_auto_calculation',
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text, nullable=False),
        sa.Column('reference', sa.Text),
        sa.Column('status', sa.Text),
        sa.Column('certificate_reference', sa.Text),
        sa.Column('certified_amount', sa.Float),
        sa.Column('retention_rate', sa.Float),
        sa.Column('retention_cap', sa.Float),
        sa.Column('previously_retained', sa.Float),
        sa.Column('retention_amount', sa.Float),
        sa.Column('ledger_balance', sa.Float),
        sa.Column('release_trigger', sa.Text),
        sa.Column('release_amount', sa.Float),
    )
    op.create_table(
        'delay_damages_accrual',
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text, nullable=False),
        sa.Column('reference', sa.Text),
        sa.Column('status', sa.Text),
        sa.Column('completion_date', sa.Text),
        sa.Column('revised_completion_date', sa.Text),
        sa.Column('as_of_date', sa.Text),
        sa.Column('delay_damages_rate', sa.Float),
        sa.Column('rate_period', sa.Text),
        sa.Column('delay_damages_cap', sa.Float),
        sa.Column('days_late', sa.Float),
        sa.Column('accrued_amount', sa.Float),
        sa.Column('capped', sa.Boolean),
        sa.Column('calculation_trail', sa.Text),
    )
    op.create_table(
        'client_reviewer_signoff_routing',
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text, nullable=False),
        sa.Column('reference', sa.Text),
        sa.Column('status', sa.Text),
        sa.Column('certificate_reference', sa.Text),
        sa.Column('reviewer', sa.Text),
        sa.Column('routed_to', sa.Text),
        sa.Column('decision', sa.Text),
        sa.Column('decided_at', sa.Text),
        sa.Column('final', sa.Boolean),
    )
    op.create_table(
        'contract_commercial_settings',
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text, nullable=False),
        sa.Column('reference', sa.Text),
        sa.Column('status', sa.Text),
        sa.Column('contract_sum', sa.Float),
        sa.Column('retention_rate', sa.Float),
        sa.Column('retention_cap', sa.Float),
        sa.Column('retention_release_terms', sa.Text),
        sa.Column('delay_damages_rate', sa.Float),
        sa.Column('delay_damages_period', sa.Text),
        sa.Column('delay_damages_cap', sa.Float),
        sa.Column('contractual_completion_date', sa.Text),
        sa.Column('certification_terms', sa.Text),
        sa.Column('interest_terms', sa.Text),
    )
    op.create_table(
        'role_based_permissions',
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text, nullable=False),
        sa.Column('reference', sa.Text),
        sa.Column('status', sa.Text),
        sa.Column('principal', sa.Text),
        sa.Column('role', sa.Text),
        sa.Column('permission', sa.Text),
        sa.Column('allowed', sa.Boolean),
    )
    op.create_table(
        'certificate_audit_history',
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text, nullable=False),
        sa.Column('reference', sa.Text),
        sa.Column('status', sa.Text),
        sa.Column('certificate_reference', sa.Text),
        sa.Column('actor', sa.Text),
        sa.Column('event', sa.Text),
        sa.Column('changes', sa.Text),
        sa.Column('recorded_at', sa.Text),
    )
    op.create_table(
        'code',
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text, nullable=False),
        sa.Column('reference', sa.Text),
        sa.Column('status', sa.Text),
        sa.Column('code', sa.Text),
        sa.Column('operation', sa.Text),
    )
    op.create_table(
        'config',
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text, nullable=False),
        sa.Column('reference', sa.Text),
        sa.Column('status', sa.Text),
        sa.Column('key', sa.Text),
        sa.Column('value', sa.Text),
    )
    op.create_table(
        'review',
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text, nullable=False),
        sa.Column('reference', sa.Text),
        sa.Column('status', sa.Text),
        sa.Column('review_reference', sa.Text),
        sa.Column('decision', sa.Text),
        sa.Column('notes', sa.Text),
    )
    op.create_table(
        'team',
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text, nullable=False),
        sa.Column('reference', sa.Text),
        sa.Column('status', sa.Text),
        sa.Column('team_reference', sa.Text),
        sa.Column('member', sa.Text),
        sa.Column('role', sa.Text),
    )
    op.create_table(
        'workflow',
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text, nullable=False),
        sa.Column('reference', sa.Text),
        sa.Column('status', sa.Text),
        sa.Column('pipeline', sa.Text),
        sa.Column('steps', sa.Text),
    )
    op.create_table(
        'notification',
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text, nullable=False),
        sa.Column('reference', sa.Text),
        sa.Column('status', sa.Text),
        sa.Column('recipient', sa.Text),
        sa.Column('message', sa.Text),
        sa.Column('channel', sa.Text),
    )


def downgrade() -> None:
    op.drop_table('notification')
    op.drop_table('workflow')
    op.drop_table('team')
    op.drop_table('review')
    op.drop_table('config')
    op.drop_table('code')
    op.drop_table('certificate_audit_history')
    op.drop_table('role_based_permissions')
    op.drop_table('contract_commercial_settings')
    op.drop_table('client_reviewer_signoff_routing')
    op.drop_table('delay_damages_accrual')
    op.drop_table('retention_auto_calculation')
    op.drop_table('payment_certificate_lifecycle')
