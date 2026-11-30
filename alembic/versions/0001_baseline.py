"""Baseline schema: one table per capability entity."""

from alembic import op
import sqlalchemy as sa

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'fleet_asset_register',
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(), nullable=False),
        sa.Column("created_at", sa.String()),
        sa.Column("updated_at", sa.String()),
        sa.Column('reference', sa.Text()),
        sa.Column('asset_number', sa.Text()),
        sa.Column('machine_type', sa.Text()),
        sa.Column('size_class', sa.Text()),
        sa.Column('make', sa.Text()),
        sa.Column('model', sa.Text()),
        sa.Column('year', sa.Integer()),
        sa.Column('purchase_cost', sa.Float()),
        sa.Column('machine_status', sa.Text()),
        sa.Column('meter_hours', sa.Float()),
        sa.Column('service_interval_hours', sa.Float()),
        sa.Column('registration_expiry', sa.Text()),
        sa.Column('insurance_expiry', sa.Text()),
        sa.Column('attachments', sa.Text()),
        sa.Column('location', sa.Text()),
        sa.Column('status', sa.Text()),
    )
    op.create_table(
        'customer_site_records',
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(), nullable=False),
        sa.Column("created_at", sa.String()),
        sa.Column("updated_at", sa.String()),
        sa.Column('reference', sa.Text()),
        sa.Column('company_name', sa.Text()),
        sa.Column('contact_name', sa.Text()),
        sa.Column('email', sa.Text()),
        sa.Column('phone', sa.Text()),
        sa.Column('abn', sa.Text()),
        sa.Column('site_address', sa.Text()),
        sa.Column('suburb', sa.Text()),
        sa.Column('delivery_access_notes', sa.Text()),
        sa.Column('status', sa.Text()),
    )
    op.create_table(
        'hire_agreements_booking',
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(), nullable=False),
        sa.Column("created_at", sa.String()),
        sa.Column("updated_at", sa.String()),
        sa.Column('reference', sa.Text()),
        sa.Column('machine_id', sa.Text()),
        sa.Column('customer_id', sa.Text()),
        sa.Column('hire_start', sa.Text()),
        sa.Column('hire_end', sa.Text()),
        sa.Column('daily_rate', sa.Float()),
        sa.Column('weekly_rate', sa.Float()),
        sa.Column('hire_type', sa.Text()),
        sa.Column('bond_type', sa.Text()),
        sa.Column('delivery_charge', sa.Float()),
        sa.Column('pickup_charge', sa.Float()),
        sa.Column('extension_days', sa.Integer()),
        sa.Column('early_return', sa.Boolean()),
        sa.Column('status', sa.Text()),
    )
    op.create_table(
        'rate_card_quoting',
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(), nullable=False),
        sa.Column("created_at", sa.String()),
        sa.Column("updated_at", sa.String()),
        sa.Column('reference', sa.Text()),
        sa.Column('machine_class', sa.Text()),
        sa.Column('daily_rate', sa.Float()),
        sa.Column('weekly_rate', sa.Float()),
        sa.Column('minimum_hire_days', sa.Float()),
        sa.Column('hire_type', sa.Text()),
        sa.Column('display_mode', sa.Text()),
        sa.Column('gst_amount', sa.Float()),
        sa.Column('total_incl_gst', sa.Float()),
        sa.Column('status', sa.Text()),
    )
    op.create_table(
        'hire_invoicing_and_receivables',
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(), nullable=False),
        sa.Column("created_at", sa.String()),
        sa.Column("updated_at", sa.String()),
        sa.Column('reference', sa.Text()),
        sa.Column('invoice_number', sa.Text()),
        sa.Column('customer_id', sa.Text()),
        sa.Column('hire_id', sa.Text()),
        sa.Column('description', sa.Text()),
        sa.Column('subtotal', sa.Float()),
        sa.Column('gst_amount', sa.Float()),
        sa.Column('total', sa.Float()),
        sa.Column('amount_paid', sa.Float()),
        sa.Column('due_date', sa.Text()),
        sa.Column('status', sa.Text()),
    )
    op.create_table(
        'delivery_pickup_scheduling',
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(), nullable=False),
        sa.Column("created_at", sa.String()),
        sa.Column("updated_at", sa.String()),
        sa.Column('reference', sa.Text()),
        sa.Column('machine_id', sa.Text()),
        sa.Column('customer_id', sa.Text()),
        sa.Column('run_date', sa.Text()),
        sa.Column('direction', sa.Text()),
        sa.Column('truck', sa.Text()),
        sa.Column('driver', sa.Text()),
        sa.Column('subcontractor', sa.Text()),
        sa.Column('site_address', sa.Text()),
        sa.Column('status', sa.Text()),
    )
    op.create_table(
        'maintenance_servicing',
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(), nullable=False),
        sa.Column("created_at", sa.String()),
        sa.Column("updated_at", sa.String()),
        sa.Column('reference', sa.Text()),
        sa.Column('machine_id', sa.Text()),
        sa.Column('service_type', sa.Text()),
        sa.Column('service_date', sa.Text()),
        sa.Column('meter_hours', sa.Float()),
        sa.Column('cost', sa.Float()),
        sa.Column('downtime_start', sa.Text()),
        sa.Column('downtime_end', sa.Text()),
        sa.Column('notes', sa.Text()),
        sa.Column('status', sa.Text()),
    )
    op.create_table(
        'condition_damage_reporting',
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(), nullable=False),
        sa.Column("created_at", sa.String()),
        sa.Column("updated_at", sa.String()),
        sa.Column('reference', sa.Text()),
        sa.Column('machine_id', sa.Text()),
        sa.Column('hire_id', sa.Text()),
        sa.Column('customer_id', sa.Text()),
        sa.Column('inspection_stage', sa.Text()),
        sa.Column('condition_grade', sa.Text()),
        sa.Column('damage_notes', sa.Text()),
        sa.Column('photo_refs', sa.Text()),
        sa.Column('damage_charge', sa.Float()),
        sa.Column('status', sa.Text()),
    )
    op.create_table(
        'audit',
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(), nullable=False),
        sa.Column("created_at", sa.String()),
        sa.Column("updated_at", sa.String()),
        sa.Column('reference', sa.Text()),
        sa.Column('event_type', sa.Text()),
        sa.Column('actor', sa.Text()),
        sa.Column('resource', sa.Text()),
        sa.Column('detail', sa.Text()),
        sa.Column('status', sa.Text()),
    )
    op.create_table(
        'auth',
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(), nullable=False),
        sa.Column("created_at", sa.String()),
        sa.Column("updated_at", sa.String()),
        sa.Column('reference', sa.Text()),
        sa.Column('principal', sa.Text()),
        sa.Column('role', sa.Text()),
        sa.Column('token_ref', sa.Text()),
        sa.Column('decision', sa.Text()),
        sa.Column('status', sa.Text()),
    )
    op.create_table(
        'construction',
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(), nullable=False),
        sa.Column("created_at", sa.String()),
        sa.Column("updated_at", sa.String()),
        sa.Column('reference', sa.Text()),
        sa.Column('document_type', sa.Text()),
        sa.Column('concrete_volume_m3', sa.Float()),
        sa.Column('steel_weight_kg', sa.Float()),
        sa.Column('floor_area_m2', sa.Float()),
        sa.Column('confidence', sa.Float()),
        sa.Column('summary', sa.Text()),
        sa.Column('status', sa.Text()),
    )
    op.create_table(
        'dashboard',
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(), nullable=False),
        sa.Column("created_at", sa.String()),
        sa.Column("updated_at", sa.String()),
        sa.Column('reference', sa.Text()),
        sa.Column('widget', sa.Text()),
        sa.Column('layout', sa.Text()),
        sa.Column('metric', sa.Text()),
        sa.Column('value', sa.Float()),
        sa.Column('status', sa.Text()),
    )
    op.create_table(
        'email',
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(), nullable=False),
        sa.Column("created_at", sa.String()),
        sa.Column("updated_at", sa.String()),
        sa.Column('reference', sa.Text()),
        sa.Column('to', sa.Text()),
        sa.Column('subject', sa.Text()),
        sa.Column('body', sa.Text()),
        sa.Column('provider', sa.Text()),
        sa.Column('delivery_status', sa.Text()),
        sa.Column('status', sa.Text()),
    )
    op.create_table(
        'google_drive',
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(), nullable=False),
        sa.Column("created_at", sa.String()),
        sa.Column("updated_at", sa.String()),
        sa.Column('reference', sa.Text()),
        sa.Column('document_name', sa.Text()),
        sa.Column('folder', sa.Text()),
        sa.Column('file_id', sa.Text()),
        sa.Column('mime_type', sa.Text()),
        sa.Column('content_hash', sa.Text()),
        sa.Column('status', sa.Text()),
    )
    op.create_table(
        'insurance',
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(), nullable=False),
        sa.Column("created_at", sa.String()),
        sa.Column("updated_at", sa.String()),
        sa.Column('reference', sa.Text()),
        sa.Column('policy_number', sa.Text()),
        sa.Column('cover_type', sa.Text()),
        sa.Column('loss_ratio', sa.Float()),
        sa.Column('combined_ratio', sa.Float()),
        sa.Column('confidence', sa.Float()),
        sa.Column('summary', sa.Text()),
        sa.Column('status', sa.Text()),
    )
    op.create_table(
        'search',
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(), nullable=False),
        sa.Column("created_at", sa.String()),
        sa.Column("updated_at", sa.String()),
        sa.Column('reference', sa.Text()),
        sa.Column('query', sa.Text()),
        sa.Column('result_count', sa.Integer()),
        sa.Column('top_result', sa.Text()),
        sa.Column('status', sa.Text()),
    )
    op.create_table(
        'voice',
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(), nullable=False),
        sa.Column("created_at", sa.String()),
        sa.Column("updated_at", sa.String()),
        sa.Column('reference', sa.Text()),
        sa.Column('operation', sa.Text()),
        sa.Column('language', sa.Text()),
        sa.Column('transcript', sa.Text()),
        sa.Column('audio_ref', sa.Text()),
        sa.Column('status', sa.Text()),
    )


def downgrade() -> None:
    op.drop_table('voice')
    op.drop_table('search')
    op.drop_table('insurance')
    op.drop_table('google_drive')
    op.drop_table('email')
    op.drop_table('dashboard')
    op.drop_table('construction')
    op.drop_table('auth')
    op.drop_table('audit')
    op.drop_table('condition_damage_reporting')
    op.drop_table('maintenance_servicing')
    op.drop_table('delivery_pickup_scheduling')
    op.drop_table('hire_invoicing_and_receivables')
    op.drop_table('rate_card_quoting')
    op.drop_table('hire_agreements_booking')
    op.drop_table('customer_site_records')
    op.drop_table('fleet_asset_register')
