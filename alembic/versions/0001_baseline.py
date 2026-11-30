"""Baseline schema: one table per capability, plus the work queue.

Every table carries tenant_id. Schema is real DDL here and nowhere else:
app/store.connect() never creates a table.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "contractor_profiles_service_menu_and_suburbs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("reference", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=True),
        sa.Column("contractor_name", sa.Text(), nullable=True),
        sa.Column("contact_email", sa.Text(), nullable=True),
        sa.Column("city", sa.Text(), nullable=True),
        sa.Column("active_suburbs", sa.Text(), nullable=True),
        sa.Column("service_menu", sa.Text(), nullable=True),
        sa.Column("base_price", sa.Text(), nullable=True),
        sa.Column("abn", sa.Text(), nullable=True),
        sa.Column("service_radius_km", sa.Text(), nullable=True),
    )
    op.create_index("ix_contractor_profiles_service_menu_and_suburbs_tenant", "contractor_profiles_service_menu_and_suburbs", ["tenant_id"])

    op.create_table(
        "contractor_availability_and_schedule",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("reference", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=True),
        sa.Column("contractor_id", sa.Text(), nullable=True),
        sa.Column("weekday", sa.Text(), nullable=True),
        sa.Column("start_time", sa.Text(), nullable=True),
        sa.Column("end_time", sa.Text(), nullable=True),
        sa.Column("capacity", sa.Text(), nullable=True),
        sa.Column("available", sa.Text(), nullable=True),
    )
    op.create_index("ix_contractor_availability_and_schedule_tenant", "contractor_availability_and_schedule", ["tenant_id"])

    op.create_table(
        "customer_browse_and_book_by_suburb_and_availabil",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("reference", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=True),
        sa.Column("customer_id", sa.Text(), nullable=True),
        sa.Column("contractor_id", sa.Text(), nullable=True),
        sa.Column("suburb", sa.Text(), nullable=True),
        sa.Column("service", sa.Text(), nullable=True),
        sa.Column("booking_date", sa.Text(), nullable=True),
        sa.Column("start_time", sa.Text(), nullable=True),
        sa.Column("budget_min", sa.Text(), nullable=True),
        sa.Column("budget_max", sa.Text(), nullable=True),
        sa.Column("confirmation_mode", sa.Text(), nullable=True),
    )
    op.create_index("ix_customer_browse_and_book_by_suburb_and_availabil_tenant", "customer_browse_and_book_by_suburb_and_availabil", ["tenant_id"])

    op.create_table(
        "aud_escrow_and_payout_split",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("reference", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=True),
        sa.Column("job_id", sa.Text(), nullable=True),
        sa.Column("amount", sa.Text(), nullable=True),
        sa.Column("platform_fee", sa.Text(), nullable=True),
        sa.Column("contractor_payout", sa.Text(), nullable=True),
        sa.Column("customer_signoff", sa.Text(), nullable=True),
        sa.Column("payout_released", sa.Text(), nullable=True),
    )
    op.create_index("ix_aud_escrow_and_payout_split_tenant", "aud_escrow_and_payout_split", ["tenant_id"])

    op.create_table(
        "contractor_onboarding_and_document_certification",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("reference", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=True),
        sa.Column("contractor_id", sa.Text(), nullable=True),
        sa.Column("document_type", sa.Text(), nullable=True),
        sa.Column("document_text", sa.Text(), nullable=True),
        sa.Column("document_hash", sa.Text(), nullable=True),
        sa.Column("approver", sa.Text(), nullable=True),
        sa.Column("decision", sa.Text(), nullable=True),
        sa.Column("certification_status", sa.Text(), nullable=True),
    )
    op.create_index("ix_contractor_onboarding_and_document_certification_tenant", "contractor_onboarding_and_document_certification", ["tenant_id"])

    op.create_table(
        "customer_non_release_blocking",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("reference", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=True),
        sa.Column("customer_id", sa.Text(), nullable=True),
        sa.Column("job_id", sa.Text(), nullable=True),
        sa.Column("release_refused", sa.Text(), nullable=True),
        sa.Column("reason_code", sa.Text(), nullable=True),
        sa.Column("blocking_status", sa.Text(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
    )
    op.create_index("ix_customer_non_release_blocking_tenant", "customer_non_release_blocking", ["tenant_id"])

    op.create_table(
        "dispute_cases_with_evidence_and_officer_decision",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("reference", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=True),
        sa.Column("contractor_id", sa.Text(), nullable=True),
        sa.Column("job_id", sa.Text(), nullable=True),
        sa.Column("case_summary", sa.Text(), nullable=True),
        sa.Column("photo_count", sa.Text(), nullable=True),
        sa.Column("attachment_count", sa.Text(), nullable=True),
        sa.Column("officer_decision", sa.Text(), nullable=True),
        sa.Column("officer_id", sa.Text(), nullable=True),
        sa.Column("decision_rationale", sa.Text(), nullable=True),
    )
    op.create_index("ix_dispute_cases_with_evidence_and_officer_decision_tenant", "dispute_cases_with_evidence_and_officer_decision", ["tenant_id"])

    op.create_table(
        "calendar_sync_and_sms_notifications",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("reference", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=True),
        sa.Column("event_type", sa.Text(), nullable=True),
        sa.Column("channel", sa.Text(), nullable=True),
        sa.Column("recipient", sa.Text(), nullable=True),
        sa.Column("message", sa.Text(), nullable=True),
    )
    op.create_index("ix_calendar_sync_and_sms_notifications_tenant", "calendar_sync_and_sms_notifications", ["tenant_id"])

    op.create_table(
        "audit",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("reference", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=True),
        sa.Column("event_name", sa.Text(), nullable=True),
        sa.Column("resource_type", sa.Text(), nullable=True),
        sa.Column("resource_id", sa.Text(), nullable=True),
        sa.Column("details", sa.Text(), nullable=True),
        sa.Column("principal_id", sa.Text(), nullable=True),
    )
    op.create_index("ix_audit_tenant", "audit", ["tenant_id"])

    op.create_table(
        "code",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("reference", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=True),
        sa.Column("language", sa.Text(), nullable=True),
        sa.Column("operation", sa.Text(), nullable=True),
        sa.Column("source_code", sa.Text(), nullable=True),
    )
    op.create_index("ix_code_tenant", "code", ["tenant_id"])

    op.create_table(
        "construction",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("reference", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=True),
        sa.Column("document_text", sa.Text(), nullable=True),
        sa.Column("analysis_type", sa.Text(), nullable=True),
    )
    op.create_index("ix_construction_tenant", "construction", ["tenant_id"])

    op.create_table(
        "google_drive",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("reference", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=True),
        sa.Column("folder_id", sa.Text(), nullable=True),
        sa.Column("query", sa.Text(), nullable=True),
        sa.Column("access_token", sa.Text(), nullable=True),
    )
    op.create_index("ix_google_drive_tenant", "google_drive", ["tenant_id"])

    op.create_table(
        "insurance",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("reference", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=True),
        sa.Column("document_text", sa.Text(), nullable=True),
        sa.Column("document_type", sa.Text(), nullable=True),
    )
    op.create_index("ix_insurance_tenant", "insurance", ["tenant_id"])

    op.create_table(
        "local_drive",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("reference", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=True),
        sa.Column("file_name", sa.Text(), nullable=True),
        sa.Column("content", sa.Text(), nullable=True),
        sa.Column("operation", sa.Text(), nullable=True),
    )
    op.create_index("ix_local_drive_tenant", "local_drive", ["tenant_id"])

    op.create_table(
        "storage",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("reference", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=True),
        sa.Column("filename", sa.Text(), nullable=True),
        sa.Column("content", sa.Text(), nullable=True),
    )
    op.create_index("ix_storage_tenant", "storage", ["tenant_id"])

    op.create_table(
        "web",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("reference", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=True),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("operation", sa.Text(), nullable=True),
        sa.Column("provider", sa.Text(), nullable=True),
    )
    op.create_index("ix_web_tenant", "web", ["tenant_id"])

    op.create_table(
        "webhook",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("reference", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=True),
        sa.Column("endpoint_name", sa.Text(), nullable=True),
        sa.Column("target_url", sa.Text(), nullable=True),
        sa.Column("event_type", sa.Text(), nullable=True),
    )
    op.create_index("ix_webhook_tenant", "webhook", ["tenant_id"])

    op.create_table(
        "email",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("reference", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=True),
        sa.Column("operation", sa.Text(), nullable=True),
        sa.Column("recipient", sa.Text(), nullable=True),
        sa.Column("subject", sa.Text(), nullable=True),
        sa.Column("body", sa.Text(), nullable=True),
    )
    op.create_index("ix_email_tenant", "email", ["tenant_id"])

    op.create_table(
        "work_queue",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("capability_id", sa.Text(), nullable=False),
        sa.Column("payload", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("result", sa.Text(), nullable=True),
        sa.Column("idempotency_key", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=True),
        sa.Column("updated_at", sa.Text(), nullable=True),
    )
    op.create_index("ix_work_queue_tenant", "work_queue", ["tenant_id"])
    op.create_index("ix_work_queue_status", "work_queue", ["status"])
    op.create_table(
        "idempotency",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("entity", sa.Text(), nullable=False),
        sa.Column("record_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=True),
    )
    op.create_index("ix_idempotency_key", "idempotency", ["key"])


def downgrade() -> None:

    op.drop_table("idempotency")
    op.drop_table("work_queue")
    op.drop_table("contractor_profiles_service_menu_and_suburbs")
    op.drop_table("contractor_availability_and_schedule")
    op.drop_table("customer_browse_and_book_by_suburb_and_availabil")
    op.drop_table("aud_escrow_and_payout_split")
    op.drop_table("contractor_onboarding_and_document_certification")
    op.drop_table("customer_non_release_blocking")
    op.drop_table("dispute_cases_with_evidence_and_officer_decision")
    op.drop_table("calendar_sync_and_sms_notifications")
    op.drop_table("audit")
    op.drop_table("code")
    op.drop_table("construction")
    op.drop_table("google_drive")
    op.drop_table("insurance")
    op.drop_table("local_drive")
    op.drop_table("storage")
    op.drop_table("web")
    op.drop_table("webhook")
    op.drop_table("email")
