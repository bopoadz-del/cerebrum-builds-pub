"""Baseline schema for the Construction Commercial Management Platform.

Every entity is named after its capability id (the stem of its handler
module). Each table carries ``tenant_id``; persistence is always
scoped to the tenant resolved from the authenticated principal.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'interim_payment_certificates',
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text, nullable=False, index=True),
        sa.Column("created_at", sa.Text),
        sa.Column('certificate_number', sa.Text, nullable=False, server_default=""),
        sa.Column('contract_reference', sa.Text),
        sa.Column('certificate_period', sa.Text),
        sa.Column('valuation_date', sa.Text),
        sa.Column('completion_date', sa.Text),
        sa.Column('boq_lines', sa.Text),
        sa.Column('measured_amount', sa.Float),
        sa.Column('previously_certified_amount', sa.Float),
        sa.Column('gross_amount', sa.Float),
        sa.Column('retention_amount', sa.Float),
        sa.Column('retention_balance', sa.Float),
        sa.Column('delay_damages_amount', sa.Float),
        sa.Column('vat_amount', sa.Float),
        sa.Column('net_amount', sa.Float),
        sa.Column('status', sa.Text),
        sa.Column('status_trail', sa.Text),
        sa.Column('certificate_action', sa.Text),
        sa.Column('actor', sa.Text),
        sa.Column('actor_role', sa.Text),
        sa.Column('client_reviewer', sa.Text),
        sa.Column('client_response', sa.Text),
        sa.Column('signoff_status', sa.Text),
        sa.Column('note', sa.Text),
        sa.Column('retention_authority_label', sa.Text),
        sa.Column('delay_damages_authority_label', sa.Text),
        sa.Column('vat_authority_label', sa.Text),
        sa.Column('authority_label', sa.Text),
    )

    op.create_table(
        'commercial_settings_control',
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text, nullable=False, index=True),
        sa.Column("created_at", sa.Text),
        sa.Column('contract_reference', sa.Text, nullable=False, server_default=""),
        sa.Column('retention_percentage', sa.Float),
        sa.Column('retention_cap', sa.Float),
        sa.Column('retention_release_trigger', sa.Text),
        sa.Column('retention_half_release_fraction', sa.Float),
        sa.Column('delay_damages_rate', sa.Float),
        sa.Column('delay_damages_cap', sa.Float),
        sa.Column('delay_damages_grace_days', sa.Integer),
        sa.Column('vat_enabled', sa.Boolean),
        sa.Column('vat_rate', sa.Float),
        sa.Column('settings_action', sa.Text),
        sa.Column('configured', sa.Boolean),
        sa.Column('settings_source', sa.Text),
        sa.Column('authority_label', sa.Text),
        sa.Column('settings_fingerprint', sa.Text),
        sa.Column('retention_release_policy', sa.Text),
        sa.Column('retention_release_share', sa.Float),
        sa.Column('vat_applicable', sa.Boolean),
    )

    op.create_table(
        'retention_ledger',
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text, nullable=False, index=True),
        sa.Column("created_at", sa.Text),
        sa.Column('contract_reference', sa.Text, nullable=False, server_default=""),
        sa.Column('certificate_reference', sa.Text),
        sa.Column('certified_amount', sa.Float),
        sa.Column('retention_percentage', sa.Float),
        sa.Column('retention_withheld', sa.Float),
        sa.Column('retention_released', sa.Float),
        sa.Column('retention_balance', sa.Float),
        sa.Column('previous_balance', sa.Float),
        sa.Column('retention_cap', sa.Float),
        sa.Column('release_trigger', sa.Text),
        sa.Column('cap_applied', sa.Boolean),
        sa.Column('ledger_action', sa.Text),
        sa.Column('authority_label', sa.Text),
    )

    op.create_table(
        'delay_damages_deduction',
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text, nullable=False, index=True),
        sa.Column("created_at", sa.Text),
        sa.Column('contract_reference', sa.Text, nullable=False, server_default=""),
        sa.Column('certificate_reference', sa.Text),
        sa.Column('completion_date', sa.Text),
        sa.Column('period_end_date', sa.Text),
        sa.Column('delay_damages_rate', sa.Float),
        sa.Column('delay_damages_cap', sa.Float),
        sa.Column('previously_deducted', sa.Float),
        sa.Column('days_late', sa.Integer),
        sa.Column('deduction_amount', sa.Float),
        sa.Column('cap_reached', sa.Boolean),
        sa.Column('traced_completion_date', sa.Text),
        sa.Column('deduction_action', sa.Text),
        sa.Column('damages_due', sa.Float),
        sa.Column('incremental_due', sa.Float),
        sa.Column('cap_remaining', sa.Float),
        sa.Column('cap_remaining_after', sa.Float),
        sa.Column('authority_label', sa.Text),
    )

    op.create_table(
        'client_reviewer_signoff',
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text, nullable=False, index=True),
        sa.Column("created_at", sa.Text),
        sa.Column('certificate_reference', sa.Text, nullable=False, server_default=""),
        sa.Column('client_reviewer', sa.Text),
        sa.Column('signoff_decision', sa.Text),
        sa.Column('response_note', sa.Text),
        sa.Column('routed_at', sa.Text),
        sa.Column('responded_at', sa.Text),
        sa.Column('channel', sa.Text),
        sa.Column('signoff_action', sa.Text),
        sa.Column('response_state', sa.Text),
        sa.Column('delivery_status', sa.Text),
        sa.Column('authority_label', sa.Text),
    )

    op.create_table(
        'role_based_permissions',
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text, nullable=False, index=True),
        sa.Column("created_at", sa.Text),
        sa.Column('member_name', sa.Text, nullable=False, server_default=""),
        sa.Column('member_role', sa.Text),
        sa.Column('resource', sa.Text),
        sa.Column('requested_permission', sa.Text),
        sa.Column('allowed', sa.Boolean),
        sa.Column('permission_action', sa.Text),
        sa.Column('role_known', sa.Boolean),
        sa.Column('decision', sa.Text),
        sa.Column('permissions', sa.Text),
        sa.Column('permission_matrix', sa.Text),
        sa.Column('authority_label', sa.Text),
    )

    op.create_table(
        'contract_document_grounding',
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text, nullable=False, index=True),
        sa.Column("created_at", sa.Text),
        sa.Column('document_id', sa.Text),
        sa.Column('document_type', sa.Text),
        sa.Column('filename', sa.Text),
        sa.Column('source_text', sa.Text),
        sa.Column('content_hash', sa.Text),
        sa.Column('clause_reference', sa.Text),
        sa.Column('clause_text', sa.Text),
        sa.Column('answer', sa.Text),
        sa.Column('extracted_clauses', sa.Text),
        sa.Column('grounding_action', sa.Text),
        sa.Column('authority_label', sa.Text),
    )

    op.create_table(
        'certificate_view_and_export',
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text, nullable=False, index=True),
        sa.Column("created_at", sa.Text),
        sa.Column('certificate_reference', sa.Text, nullable=False, server_default=""),
        sa.Column('export_format', sa.Text),
        sa.Column('include_retention', sa.Boolean),
        sa.Column('include_delay_damages', sa.Boolean),
        sa.Column('content_type', sa.Text),
        sa.Column('export_content', sa.Text),
        sa.Column('generated_at', sa.Text),
        sa.Column('export_action', sa.Text),
        sa.Column('authority_label', sa.Text),
    )

    op.create_table(
        'audit',
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text, nullable=False, index=True),
        sa.Column("created_at", sa.Text),
        sa.Column('event', sa.Text),
        sa.Column('entity', sa.Text),
        sa.Column('actor', sa.Text),
        sa.Column('detail', sa.Text),
        sa.Column('audit_action', sa.Text),
        sa.Column('entries', sa.Text),
        sa.Column('entry_id', sa.Text),
        sa.Column('ledger_count', sa.Integer),
        sa.Column('chain_verified', sa.Boolean),
        sa.Column('payload_hash', sa.Text),
        sa.Column('chain_hash', sa.Text),
        sa.Column('request_hash', sa.Text),
        sa.Column('records_walked', sa.Integer),
        sa.Column('authority_label', sa.Text),
    )

    op.create_table(
        'billing',
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text, nullable=False, index=True),
        sa.Column("created_at", sa.Text),
        sa.Column('certificate_reference', sa.Text),
        sa.Column('amount', sa.Float),
        sa.Column('usage_units', sa.Integer),
        sa.Column('customer_reference', sa.Text),
        sa.Column('billing_action', sa.Text),
        sa.Column('quota_remaining', sa.Float),
        sa.Column('authority_label', sa.Text),
    )

    op.create_table(
        'code',
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text, nullable=False, index=True),
        sa.Column("created_at", sa.Text),
        sa.Column('snippet', sa.Text),
        sa.Column('language', sa.Text),
        sa.Column('code_action', sa.Text),
        sa.Column('analysis', sa.Text),
        sa.Column('authority_label', sa.Text),
    )

    op.create_table(
        'construction',
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text, nullable=False, index=True),
        sa.Column("created_at", sa.Text),
        sa.Column('document_text', sa.Text),
        sa.Column('analysis_type', sa.Text),
        sa.Column('findings', sa.Text),
        sa.Column('quantities', sa.Text),
        sa.Column('construction_action', sa.Text),
        sa.Column('authority_label', sa.Text),
    )

    op.create_table(
        'review',
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text, nullable=False, index=True),
        sa.Column("created_at", sa.Text),
        sa.Column('certificate_reference', sa.Text),
        sa.Column('reviewer', sa.Text),
        sa.Column('rating', sa.Integer),
        sa.Column('review_text', sa.Text),
        sa.Column('review_action', sa.Text),
        sa.Column('review_id', sa.Text),
        sa.Column('submitted', sa.Boolean),
        sa.Column('reviews', sa.Text),
        sa.Column('authority_label', sa.Text),
    )

    op.create_table(
        'team',
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text, nullable=False, index=True),
        sa.Column("created_at", sa.Text),
        sa.Column('member_name', sa.Text),
        sa.Column('member_role', sa.Text),
        sa.Column('email', sa.Text),
        sa.Column('team_name', sa.Text),
        sa.Column('team_action', sa.Text),
        sa.Column('team_id', sa.Text),
        sa.Column('block_role', sa.Text),
        sa.Column('target_member', sa.Text),
        sa.Column('created', sa.Boolean),
        sa.Column('invited', sa.Boolean),
        sa.Column('updated', sa.Boolean),
        sa.Column('invitation_token', sa.Text),
        sa.Column('member_count', sa.Integer),
        sa.Column('authority_label', sa.Text),
    )

    op.create_table(
        'work_queue',
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text, nullable=False, index=True),
        sa.Column("created_at", sa.Text),
        sa.Column('capability_id', sa.Text),
        sa.Column('payload', sa.Text),
        sa.Column('status', sa.Text),
        sa.Column('idempotency_key', sa.Text),
        sa.Column('result', sa.Text),
    )

    op.create_table(
        'idempotency',
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text, nullable=False, index=True),
        sa.Column("created_at", sa.Text),
        sa.Column('key', sa.Text, nullable=False),
        sa.Column('entity', sa.Text),
        sa.Column('record_id', sa.Integer),
    )



def downgrade() -> None:
    op.drop_table('lifecycle_audit')
    op.drop_table('idempotency')
    op.drop_table('work_queue')
    op.drop_table('team')
    op.drop_table('review')
    op.drop_table('construction')
    op.drop_table('code')
    op.drop_table('billing')
    op.drop_table('audit')
    op.drop_table('certificate_view_and_export')
    op.drop_table('contract_document_grounding')
    op.drop_table('role_based_permissions')
    op.drop_table('client_reviewer_signoff')
    op.drop_table('delay_damages_deduction')
    op.drop_table('retention_ledger')
    op.drop_table('commercial_settings_control')
    op.drop_table('interim_payment_certificates')
