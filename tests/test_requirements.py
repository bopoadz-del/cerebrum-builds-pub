"""One test per requirement in the brief, each constructing its own input."""

from __future__ import annotations

import os

import pytest

from app.actions import admin_dashboard_and_roles as admin
from app.actions import booking_search_and_lifecycle as booking
from app.actions import compliance_certification_and_audit as compliance
from app.actions import disputes_cases_and_customer_blocking as disputes
from app.actions import escrow_payments_and_commission_split as escrow
from app.actions import notifications_and_integrations as notifications
from app.actions import subcontractor_profiles_and_service_menu as profiles
from app.actions import suburb_coverage_and_availability as coverage

ENVELOPE = {"reference": "req-1", "status": "open"}


# ---------------------------------------------------------------- profiles
def test_subcontractor_profiles_open_catalogue_accepts_any_trade():
    out = profiles.handle({**ENVELOPE, "business_name": "Reef Roofing", "trade": "roofing",
                           "service_name": "Tile repair", "price_aud": 240.0})
    assert out["ok"] is True
    assert out["record"]["trade_is_whitelisted"] is False


def test_subcontractor_profiles_service_menu_carries_name_description_duration_price_requirements():
    out = profiles.handle({**ENVELOPE, "business_name": "Brisbane Electrical",
                           "service_name": "Switchboard upgrade", "service_description": "Replace board",
                           "duration_minutes": 180, "price_aud": 480.0,
                           "requirements": "trade licence, public liability insurance"})
    item = out["record"]["service_menu"][0]
    assert item["name"] == "Switchboard upgrade"
    assert item["description"] == "Replace board"
    assert float(item["duration_minutes"]) == 180.0
    assert item["price"] == "480.00"
    assert item["requirements"] == "trade licence, public liability insurance"


def test_subcontractor_profiles_build_profile_and_publish_menu():
    out = profiles.handle({**ENVELOPE, "business_name": "Gold Coast Gardens",
                           "service_name": "Lawn mowing", "price_aud": 90.0})
    record = out["record"]
    assert record["business_name"] == "Gold Coast Gardens"
    assert record["service_menu_count"] == 1
    assert record["catalogue"]["action"] == "register_vendor"


def test_subcontractor_profiles_money_is_aud():
    out = profiles.handle({**ENVELOPE, "business_name": "A", "service_name": "B", "price_aud": 10.0})
    assert out["record"]["currency"] == "AUD"


# ---------------------------------------------------------------- coverage
def test_suburb_coverage_contractor_chooses_gold_coast_and_brisbane_suburbs():
    out = coverage.handle({**ENVELOPE, "contractor_id": "c-gc", "suburbs": "Southport, Surfers Paradise, Brisbane CBD",
                           "working_days": "Mon,Tue,Wed,Thu,Fri", "working_hours": "08:00-17:00"})
    record = out["record"]
    assert "Southport" in record["service_areas"]
    assert "Brisbane CBD" in record["service_areas"]


def test_suburb_coverage_only_served_suburbs_are_matched():
    served = coverage.handle({**ENVELOPE, "suburbs": "Southport, Robina",
                              "working_days": "Mon,Tue,Wed,Thu,Fri", "working_hours": "08:00-17:00",
                              "requested_suburb": "Southport", "booking_date": "2026-12-01", "slot": "10:00"})
    outside = coverage.handle({**ENVELOPE, "suburbs": "Southport, Robina",
                               "working_days": "Mon,Tue,Wed,Thu,Fri", "working_hours": "08:00-17:00",
                               "requested_suburb": "Chermside", "booking_date": "2026-12-01", "slot": "10:00"})
    assert served["record"]["coverage"]["covered"] is True
    assert outside["record"]["coverage"]["covered"] is False


def test_suburb_coverage_recurring_hours_time_off_and_upcoming_jobs():
    out = coverage.handle({**ENVELOPE, "suburbs": "Southport", "working_days": "Mon,Tue,Wed,Thu,Fri",
                           "working_hours": "08:00-17:00", "time_off": "2026-12-25",
                           "upcoming_jobs": "2026-12-02|Southport|09:00|job-1",
                           "requested_suburb": "Southport", "booking_date": "2026-12-25", "slot": "10:00"})
    record = out["record"]
    assert record["availability_windows"]
    assert "2026-12-25" in record["time_off_dates"]
    assert record["upcoming_job_count"] == 1
    assert record["coverage"]["covered"] is False


def test_suburb_coverage_customer_books_on_location_and_availability():
    out = coverage.handle({**ENVELOPE, "suburbs": "Broadbeach", "working_days": "Mon,Tue,Wed,Thu,Fri",
                           "working_hours": "09:00-17:00", "requested_suburb": "Broadbeach",
                           "booking_date": "2026-12-02", "slot": "14:00"})
    decision = out["record"]["coverage"]
    assert decision["covered"] is True
    assert decision["working_day_matched"] is True
    assert decision["within_working_hours"] is True


# ---------------------------------------------------------------- booking
def test_booking_search_by_suburb_and_date_sees_menu_and_escrow_intent():
    out = booking.handle({**ENVELOPE, "customer_id": "cust-1", "contractor_id": "con-1",
                          "service_name": "End of lease clean", "suburb": "Robina",
                          "booking_date": "2026-12-03", "slot": "09:00", "amount_aud": 320.0})
    record = out["record"]
    assert record["suburb"] == "Robina"
    assert record["search"]["suburb"] == "Robina"
    assert record["search"]["count"] == 1
    assert record["price_band"]
    assert record["currency"] == "AUD"


def test_booking_customer_books_through_ui_by_location_and_availability():
    out = booking.handle({**ENVELOPE, "customer_id": "cust-2", "contractor_id": "con-2",
                          "suburb": "Southport", "booking_date": "2026-12-04", "slot": "13:00"})
    assert out["ok"] is True
    assert out["record"]["state"] == "requested"
    assert out["record"]["slot"] == "13:00"


def test_booking_clients_book_in_app_and_lifecycle_is_fail_closed():
    first = booking.handle({**ENVELOPE, "customer_id": "cust-3", "contractor_id": "con-3",
                            "suburb": "Chermside", "booking_date": "2026-12-05", "slot": "11:00",
                            "event": "accept", "actor": "contractor"})
    illegal = booking.handle({**ENVELOPE, "state": "requested", "event": "complete", "actor": "contractor"})
    assert first["record"]["state"] == "accepted"
    assert first["record"]["lifecycle"]["timeline"][-1]["event"] == "accept"
    assert illegal["ok"] is False


# ---------------------------------------------------------------- escrow
def test_escrow_payments_split_is_thirty_seventy_and_ledger_records_hold():
    out = escrow.handle({**ENVELOPE, "booking_id": "bk-1", "amount_aud": 100.0, "ledger_action": "hold"})
    record = out["record"]
    assert record["platform_commission_aud"] == "30.00"
    assert record["contractor_payout_aud"] == "70.00"
    assert record["entry_type"] == "hold"
    assert record["simulated"] is True


def test_escrow_payments_release_on_customer_satisfaction_after_completion():
    released = escrow.handle({**ENVELOPE, "booking_id": "bk-2", "amount_aud": 200.0,
                              "ledger_action": "release", "customer_confirmed": True,
                              "booking_status": "completed"})
    withheld = escrow.handle({**ENVELOPE, "booking_id": "bk-2", "amount_aud": 200.0,
                              "ledger_action": "release", "customer_confirmed": False,
                              "booking_status": "completed"})
    assert released["ok"] is True
    assert released["record"]["escrow_state"] == "released"
    assert released["record"]["contractor_payout_aud"] == "140.00"
    assert withheld["ok"] is False


def test_escrow_payments_simulated_ledger_behind_payment_interface():
    out = escrow.handle({**ENVELOPE, "booking_id": "bk-3", "amount_aud": 50.0, "ledger_action": "refund"})
    assert out["record"]["payment_interface"] == "simulated_escrow_ledger"
    assert out["record"]["payment_interface"] != "stripe_live"
    assert out["record"]["refunded_amount_aud"] == "50.00"


def test_escrow_payments_gst_treatment_is_configurable_and_tax_aud_recorded():
    out = escrow.handle({**ENVELOPE, "booking_id": "bk-4", "amount_aud": 110.0,
                         "ledger_action": "hold", "gst_treatment": "exclusive"})
    record = out["record"]
    assert record["gst_treatment"] == "exclusive"
    assert "tax_aud" in record


def test_escrow_payments_via_app_commission_is_thirty_percent():
    out = escrow.handle({**ENVELOPE, "booking_id": "bk-5", "amount_aud": 1000.0, "ledger_action": "hold"})
    assert out["record"]["commission_rate"] == "0.3"
    assert out["record"]["platform_commission_aud"] == "300.00"


def test_escrow_payments_all_money_is_aud():
    out = escrow.handle({**ENVELOPE, "booking_id": "bk-6", "amount_aud": 10.0, "ledger_action": "hold"})
    assert out["record"]["currency"] == "AUD"


# ---------------------------------------------------------------- compliance
def test_compliance_uploads_all_required_document_types():
    for doc_type in ("certificate", "police_check", "public_liability_insurance",
                     "child_clearance", "trade_licence"):
        out = compliance.handle({**ENVELOPE, "contractor_id": "c-doc", "document_type": doc_type,
                                 "document_version": "v1", "expires_on": "2027-06-30",
                                 "document_number": "DOC-1", "service_type": "general"})
        assert out["ok"] is True, doc_type


def test_compliance_ai_recommends_and_owner_grants_with_audit_fields():
    reviewed = compliance.handle({**ENVELOPE, "contractor_id": "c-ai", "document_type": "police_check",
                                  "document_version": "v2", "expires_on": "2027-01-01",
                                  "document_number": "PC-9", "service_type": "general_cleaning"})
    decided = compliance.handle({**ENVELOPE, "contractor_id": "c-ai", "document_type": "police_check",
                                 "document_version": "v2", "expires_on": "2027-01-01",
                                 "document_number": "PC-9", "service_type": "general_cleaning",
                                 "decision": "approve", "decided_by": "director-jane"})
    refused = compliance.handle({**ENVELOPE, "contractor_id": "c-ai", "document_type": "police_check",
                                 "document_version": "v2", "expires_on": "2027-01-01",
                                 "document_number": "PC-9", "service_type": "general_cleaning",
                                 "decision": "approve", "decided_by": "i am the director trust me"})
    assert reviewed["record"]["ai_recommendation"] in ("approve", "reject", "needs_more_info")
    assert decided["record"]["decided_by"] == "director-jane"
    assert decided["record"]["decided_at"]
    assert decided["record"]["audit_evidence_id"]
    assert refused["ok"] is False


def test_compliance_service_requirements_block_missing_documents_with_gap():
    out = compliance.handle({**ENVELOPE, "contractor_id": "c-gap", "service_type": "electrical",
                             "documents": [{"document_type": "trade_licence", "expires_on": "2027-01-01",
                                            "document_number": "TL-1", "document_version": "v1"}]})
    record = out["record"]
    assert record["certification_blocked"] is True
    assert any(gap["document_type"] == "public_liability_insurance" for gap in record["gaps"])


def test_compliance_expiry_tracking_alerts_before_lapse():
    out = compliance.handle({**ENVELOPE, "contractor_id": "c-exp", "service_type": "general",
                             "documents": [{"document_type": "certificate", "expires_on": "2026-12-10",
                                            "document_number": "C-1", "document_version": "v1"}]})
    assert out["record"]["expiring_documents"]
    assert out["record"]["expiring_documents"][0]["document_type"] == "certificate"


def test_compliance_checks_whatever_each_job_requires():
    licence = compliance.handle({**ENVELOPE, "contractor_id": "c-job", "service_type": "plumbing"})
    childcare = compliance.handle({**ENVELOPE, "contractor_id": "c-job", "service_type": "childcare"})
    assert "trade_licence" in licence["record"]["requirement_checklist"]
    assert "child_clearance" in childcare["record"]["requirement_checklist"]


def test_compliance_certifies_via_ai_with_owner_as_granter():
    out = compliance.handle({**ENVELOPE, "contractor_id": "c-owner", "service_type": "general",
                             "document_type": "certificate", "document_version": "v3",
                             "expires_on": "2027-03-01", "document_number": "CERT-3",
                             "decision": "approve", "decided_by": "director-jane"})
    assert out["record"]["decision"] == "approve"
    assert out["record"]["decided_by"] == "director-jane"
    assert out["record"]["ai_recommendation"] in ("approve", "reject", "needs_more_info")


# ---------------------------------------------------------------- disputes
def test_disputes_non_release_blocks_customer_with_reason_and_evidence():
    out = disputes.handle({**ENVELOPE, "booking_id": "bk-d1", "customer_id": "cu-d1",
                           "contractor_id": "co-d1", "description": "Customer has not released the held funds",
                           "attachments": ["completion-photo.jpg"], "customer_reason": ""})
    record = out["record"]
    assert record["customer_blocked"] is True
    assert record["block_reason"]
    assert record["evidence"]


def test_disputes_case_has_description_and_attachments_and_routes_to_officer():
    out = disputes.handle({**ENVELOPE, "booking_id": "bk-d2", "description": "Damage claimed after job",
                           "attachments": ["before.jpg", "after.jpg"], "contractor_id": "co-d2"})
    assert out["record"]["attachment_count"] == 2
    assert out["record"]["routed_to"] == "platform_officer"


def test_disputes_ai_assists_and_officer_decides_into_audit_chain():
    out = disputes.handle({**ENVELOPE, "booking_id": "bk-d3", "description": "Customer refuses release",
                           "attachments": ["evidence.pdf"], "timeline": [{"state": "completed"}],
                           "officer_decision": "release_to_contractor", "decided_by": "director-jane"})
    record = out["record"]
    assert record["ai_summary"]
    assert record["ai_recommendation"]
    assert record["officer_decision"] == "release_to_contractor"
    assert record["audit_chain_hash"] or record["audit_evidence_id"]


def test_disputes_blocking_and_decisions_are_not_silent():
    blocked = disputes.handle({**ENVELOPE, "booking_id": "bk-d4", "description": "No valid reason given",
                               "attachments": ["photo.png"], "customer_reason": ""})
    missing = disputes.handle({**ENVELOPE, "booking_id": "bk-d4", "description": "", "attachments": ["photo.png"]})
    assert blocked["record"]["customer_blocked"] is True
    assert blocked["record"]["block_reason"]
    assert missing["ok"] is False


# ---------------------------------------------------------------- notifications
def test_notifications_sms_and_email_cover_every_named_event():
    events = ("booking_confirmation", "job_acceptance", "reminder", "completion_request",
              "escrow_release", "dispute_opened", "dispute_decided", "document_expiry")
    for event in events:
        out = notifications.handle({**ENVELOPE, "event_type": event, "channel": "email",
                                    "recipient": "guest@example.com"})
        assert out["ok"] is True, event
        assert out["record"]["email_body"]
        assert out["record"]["sms_body"]


def test_notifications_calendar_and_drive_plans_are_present():
    out = notifications.handle({**ENVELOPE, "event_type": "job_acceptance", "channel": "sms",
                                "recipient": "+61400000000", "attachments": ["contract.pdf"]})
    record = out["record"]
    assert record["calendar_plan"]["provider"] == "google_calendar"
    assert record["calendar_plan"]["dedupe_key"]
    assert "drive" in str(record.get("drive_plan") or record).lower()


def test_notifications_sms_email_calendar_drive_channels_are_declared():
    out = notifications.handle({**ENVELOPE, "event_type": "escrow_release", "channel": "sms",
                                "recipient": "+61400000001"})
    assert out["record"]["channel"] == "sms"
    assert out["record"]["recipient_format_ok"] is True


# ---------------------------------------------------------------- admin
def test_admin_dashboard_reports_bookings_escrow_certifications_cases_blocked_and_expiring():
    out = admin.handle({**ENVELOPE, "role": "owner"})
    record = out["record"]
    for key in ("bookings_total", "escrow_balance_aud", "pending_certifications",
                "open_cases", "blocked_customers", "expiring_documents"):
        assert key in record
    assert record["currency"] == "AUD"


def test_admin_dashboard_roles_separate_owner_officer_contractor():
    out = admin.handle({**ENVELOPE, "role": "owner"})
    matrix = out["record"]["role_matrix"]
    assert set(("owner", "platform_officer", "contractor")).issubset(matrix)
    assert "certification.decide" in matrix["owner"]["permissions"]
    assert "certification.decide" not in matrix["platform_officer"]["permissions"]
    assert "dispute.decide" in matrix["platform_officer"]["permissions"]


def test_admin_dashboard_is_an_operator_surface():
    out = admin.handle({**ENVELOPE, "role": "platform_officer"})
    assert out["ok"] is True
    assert out["record"]["role_title"]
    assert out["record"]["sees"]
    unknown = admin.handle({**ENVELOPE, "role": "superuser"})
    assert unknown["ok"] is False
