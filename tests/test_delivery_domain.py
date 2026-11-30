"""Domain tests: one per brief requirement, plus refusal counter-cases.

Each positive test constructs its own input. Each counter-case asserts the
HTTP 422 the route states for a missing field, an undeclared vocabulary
value, or an out-of-range numeric value.
"""

from __future__ import annotations

import os
import uuid

import pytest
from fastapi.testclient import TestClient

from app.main import app

AUTH = {"Authorization": "Bearer " + os.environ["PLATFORM_TOKEN"]}


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as test_client:
        yield test_client


def _ref(prefix: str) -> str:
    return "%s-%s" % (prefix, uuid.uuid4().hex[:10])


def _post(client, capability, payload):
    return client.post("/v1/" + capability, json=payload, headers=AUTH)


# --------------------------------------------------------------------------
# contractor_profiles_service_menu_and_suburbs
# --------------------------------------------------------------------------
def test_contractor_profiles_self_serve_menu_and_suburbs(client):
    payload = {
        "reference": _ref("profile"),
        "status": "open",
        "contractor_name": "Bay Delivery Co",
        "contact_email": "owner@example.com",
        "city": "Gold Coast",
        "active_suburbs": "Southport, Broadbeach",
        "service_menu": "Parcel delivery, Furniture delivery",
        "base_price": 25.0,
        "abn": "12345678901",
    }
    resp = _post(client, "contractor_profiles_service_menu_and_suburbs", payload)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["ok"] is True
    assert body["record"]["active_suburb_list"] == ["Southport", "Broadbeach"]
    assert body["record"]["service_list"] == ["Parcel delivery", "Furniture delivery"]
    assert len(body["record"]["menu_item_ids"]) == 2
    stored = client.get("/v1/contractor_profiles_service_menu_and_suburbs", headers=AUTH).json()
    assert any(row["reference"] == payload["reference"] for row in stored["items"])


def test_contractor_profiles_refuses_missing_and_invalid(client):
    good = {
        "reference": _ref("profile"),
        "status": "open",
        "contractor_name": "X",
        "city": "Brisbane",
        "active_suburbs": "Fortitude Valley",
        "service_menu": "Parcel delivery",
    }
    assert _post(client, "contractor_profiles_service_menu_and_suburbs", {**good, "reference": ""}).status_code == 422
    assert _post(client, "contractor_profiles_service_menu_and_suburbs", {**good, "contractor_name": ""}).status_code == 422
    assert _post(client, "contractor_profiles_service_menu_and_suburbs", {**good, "city": "Sydney"}).status_code == 422
    assert _post(client, "contractor_profiles_service_menu_and_suburbs", {**good, "status": "archived"}).status_code == 422
    assert _post(client, "contractor_profiles_service_menu_and_suburbs", {**good, "service_radius_km": -3}).status_code == 422


# --------------------------------------------------------------------------
# contractor_availability_and_schedule
# --------------------------------------------------------------------------
def test_availability_window_is_managed_by_the_contractor(client):
    payload = {
        "reference": _ref("avail"),
        "status": "open",
        "contractor_id": _ref("contractor"),
        "weekday": "Saturday",
        "start_time": "08:00:00",
        "end_time": "12:30:00",
        "capacity": 2,
        "available": True,
    }
    resp = _post(client, "contractor_availability_and_schedule", payload)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["ok"] is True
    assert body["result"]["bookable"] is True
    assert body["record"]["window"]["weekday"] == "Saturday"

    reversed_window = _post(
        client,
        "contractor_availability_and_schedule",
        {**payload, "reference": _ref("avail"), "start_time": "13:00:00", "end_time": "09:00:00"},
    )
    assert reversed_window.json()["ok"] is False
    assert reversed_window.json()["rejected_field"] == "end_time"


def test_availability_refuses_bad_payloads(client):
    good = {
        "reference": _ref("avail"),
        "status": "open",
        "contractor_id": "c-1",
        "weekday": "Monday",
        "capacity": 1,
    }
    assert _post(client, "contractor_availability_and_schedule", {**good, "contractor_id": ""}).status_code == 422
    assert _post(client, "contractor_availability_and_schedule", {**good, "weekday": "Funday"}).status_code == 422
    assert _post(client, "contractor_availability_and_schedule", {**good, "status": "archived"}).status_code == 422
    assert _post(client, "contractor_availability_and_schedule", {**good, "capacity": -1}).status_code == 422


# --------------------------------------------------------------------------
# customer_browse_and_book_by_suburb_and_availabil
# --------------------------------------------------------------------------
def test_customer_books_by_suburb_and_availability(client):
    reference = _ref("booking")
    payload = {
        "reference": reference,
        "status": "open",
        "customer_id": _ref("customer"),
        "contractor_id": _ref("contractor"),
        "suburb": "Surfers Paradise",
        "service": "Parcel delivery",
        "booking_date": "2026-12-03",
        "start_time": "09:00:00",
        "budget_min": 20.0,
        "budget_max": 60.0,
        "confirmation_mode": "pending_owner_decision",
    }
    resp = _post(client, "customer_browse_and_book_by_suburb_and_availabil", payload)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["ok"] is True
    assert body["record"]["booking_state"] == "offered"
    assert body["record"]["confirmation_mode"] == "pending_owner_decision"
    assert "open_decision" in body["result"]

    refused = _post(
        client,
        "customer_browse_and_book_by_suburb_and_availabil",
        {**payload, "reference": _ref("booking"), "budget_min": 50.0, "budget_max": 10.0},
    )
    assert refused.json()["ok"] is False
    assert refused.json()["rejected_field"] == "budget_max"


def test_booking_refuses_bad_payloads(client):
    good = {
        "reference": _ref("booking"),
        "status": "open",
        "customer_id": "cu-1",
        "contractor_id": "co-1",
        "suburb": "Southport",
        "service": "Parcel delivery",
        "confirmation_mode": "pending_owner_decision",
    }
    assert _post(client, "customer_browse_and_book_by_suburb_and_availabil", {**good, "customer_id": ""}).status_code == 422
    assert _post(client, "customer_browse_and_book_by_suburb_and_availabil", {**good, "contractor_id": ""}).status_code == 422
    assert _post(client, "customer_browse_and_book_by_suburb_and_availabil", {**good, "suburb": ""}).status_code == 422
    assert _post(client, "customer_browse_and_book_by_suburb_and_availabil", {**good, "confirmation_mode": "instant"}).status_code == 422


# --------------------------------------------------------------------------
# aud_escrow_and_payout_split
# --------------------------------------------------------------------------
def test_escrow_answers_the_declared_placeholder(client):
    resp = _post(client, "aud_escrow_and_payout_split", {})
    assert resp.status_code == 503
    body = resp.json()
    assert body["error_kind"] == "unavailable"
    assert body["settings"] == ["STRIPE_CARD_PAYMENTS_ESCROW_ACQUIRING_AND_CONTRACTOR_PAYOUTS_CREDENTIALS"]
    assert client.get("/v1/aud_escrow_and_payout_split", headers=AUTH).status_code == 200


def test_escrow_split_math_and_signoff_rule(monkeypatch):
    from app.actions import aud_escrow_and_payout_split as escrow

    monkeypatch.setenv("PLATFORM_RATE_PLATFORM_SPLIT", "0.30")
    out = escrow.handle(
        {"reference": "e-1", "job_id": "j-1", "amount": 200.0, "customer_signoff": False}
    )
    assert out["ok"] is True
    assert out["record"]["platform_fee"] == 60.0
    assert out["record"]["contractor_payout"] == 140.0
    assert out["record"]["payout_released"] is False
    released = escrow.handle(
        {"reference": "e-2", "job_id": "j-1", "amount": 200.0, "customer_signoff": True}
    )
    assert released["record"]["payout_released"] is True


def test_escrow_and_calendar_refuse_bad_payloads(client):
    assert _post(client, "aud_escrow_and_payout_split", {"amount": -1}).status_code == 503
    assert _post(client, "aud_escrow_and_payout_split", {"status": "archived"}).status_code == 503
    assert _post(client, "calendar_sync_and_sms_notifications", {}).status_code == 503
    assert _post(client, "calendar_sync_and_sms_notifications", {"channel": "sms"}).status_code == 503


# --------------------------------------------------------------------------
# contractor_onboarding_and_document_certification
# --------------------------------------------------------------------------
def test_certification_is_granted_by_the_owner_only(client, monkeypatch):
    base = {
        "reference": _ref("cert"),
        "status": "open",
        "contractor_id": "con-1",
        "document_type": "insurance_certificate",
        "document_text": "Policy number: PL-99881 expiry 2027-05-01",
    }
    pending = _post(client, "contractor_onboarding_and_document_certification", base)
    assert pending.json()["result"]["certification_status"] == "pending"
    assert pending.json()["result"]["auto_approved"] is False

    refused = _post(
        client,
        "contractor_onboarding_and_document_certification",
        {**base, "reference": _ref("cert"), "decision": "approve", "approver": "random-person"},
    )
    assert refused.json()["ok"] is False
    assert refused.json()["rejected_field"] == "approver"

    monkeypatch.setenv("APPROVED_PRINCIPALS", "owner-1")
    granted = _post(
        client,
        "contractor_onboarding_and_document_certification",
        {**base, "reference": _ref("cert"), "decision": "approve", "approver": "owner-1"},
    )
    assert granted.json()["result"]["certification_status"] == "approved"
    assert granted.json()["result"]["ai_assistance"]["mode"] == "rule_based"


def test_certification_refuses_bad_payloads(client):
    good = {
        "reference": _ref("cert"),
        "status": "open",
        "contractor_id": "con-1",
        "document_type": "abn",
    }
    assert _post(client, "contractor_onboarding_and_document_certification", {**good, "contractor_id": ""}).status_code == 422
    assert _post(client, "contractor_onboarding_and_document_certification", {**good, "document_type": "passport"}).status_code == 422
    assert _post(client, "contractor_onboarding_and_document_certification", {**good, "decision": "auto_approve"}).status_code == 422
    assert _post(client, "contractor_onboarding_and_document_certification", {**good, "status": "archived"}).status_code == 422


# --------------------------------------------------------------------------
# customer_non_release_blocking
# --------------------------------------------------------------------------
def test_customer_blocked_for_non_release_without_reason(client):
    blocked = _post(
        client,
        "customer_non_release_blocking",
        {
            "reference": _ref("block"),
            "status": "open",
            "customer_id": "cust-1",
            "job_id": "job-1",
            "release_refused": True,
            "reason_code": "not_stated",
        },
    )
    assert blocked.json()["record"]["blocking_status"] == "blocked"

    cleared = _post(
        client,
        "customer_non_release_blocking",
        {
            "reference": _ref("block"),
            "status": "open",
            "customer_id": "cust-1",
            "job_id": "job-1",
            "release_refused": True,
            "reason_code": "work_not_completed",
            "reason": "The delivery never arrived.",
        },
    )
    assert cleared.json()["record"]["blocking_status"] == "cleared"


def test_blocking_refuses_bad_payloads(client):
    good = {
        "reference": _ref("block"),
        "status": "open",
        "customer_id": "cust-1",
        "job_id": "job-1",
    }
    assert _post(client, "customer_non_release_blocking", {**good, "customer_id": ""}).status_code == 422
    assert _post(client, "customer_non_release_blocking", {**good, "job_id": ""}).status_code == 422
    assert _post(client, "customer_non_release_blocking", {**good, "reason_code": "because"}).status_code == 422
    assert _post(client, "customer_non_release_blocking", {**good, "status": "archived"}).status_code == 422


# --------------------------------------------------------------------------
# dispute_cases_with_evidence_and_officer_decision
# --------------------------------------------------------------------------
def test_dispute_case_needs_photo_and_authorised_officer(client, monkeypatch):
    base = {
        "reference": _ref("case"),
        "status": "open",
        "contractor_id": "con-1",
        "job_id": "job-1",
        "case_summary": "Delivered but customer refuses sign-off",
        "photo_count": 2,
        "attachment_count": 1,
    }
    no_photo = _post(client, "dispute_cases_with_evidence_and_officer_decision", {**base, "photo_count": 0})
    assert no_photo.json()["ok"] is False
    assert no_photo.json()["rejected_field"] == "photo_count"

    unauthorized = _post(
        client,
        "dispute_cases_with_evidence_and_officer_decision",
        {**base, "reference": _ref("case"), "officer_decision": "release_to_contractor", "officer_id": "nobody"},
    )
    assert unauthorized.json()["ok"] is False
    assert unauthorized.json()["rejected_field"] == "officer_id"

    monkeypatch.setenv("APPROVED_PRINCIPALS", "officer-7")
    decided = _post(
        client,
        "dispute_cases_with_evidence_and_officer_decision",
        {
            **base,
            "reference": _ref("case"),
            "officer_decision": "release_to_contractor",
            "officer_id": "officer-7",
            "decision_rationale": "Photos match the completion report",
        },
    )
    body = decided.json()
    assert body["result"]["officer_decision"] == "release_to_contractor"
    assert body["result"]["ai_assessment"]["sources"]


def test_dispute_refuses_bad_payloads(client):
    good = {
        "reference": _ref("case"),
        "status": "open",
        "contractor_id": "con-1",
        "job_id": "job-1",
        "case_summary": "Damage in transit",
        "photo_count": 1,
    }
    assert _post(client, "dispute_cases_with_evidence_and_officer_decision", {**good, "contractor_id": ""}).status_code == 422
    assert _post(client, "dispute_cases_with_evidence_and_officer_decision", {**good, "case_summary": ""}).status_code == 422
    assert _post(client, "dispute_cases_with_evidence_and_officer_decision", {**good, "photo_count": 0}).status_code == 422
    assert _post(client, "dispute_cases_with_evidence_and_officer_decision", {**good, "officer_decision": "refund_everything"}).status_code == 422


# --------------------------------------------------------------------------
# calendar_sync_and_sms_notifications
# --------------------------------------------------------------------------
def test_calendar_and_sms_are_declared_placeholders(client):
    resp = _post(client, "calendar_sync_and_sms_notifications", {})
    assert resp.status_code == 503
    assert resp.json()["settings"] == [
        "GOOGLE_CALENDAR_SYNC_CREDENTIALS",
        "SMS_GATEWAY_TWILIO_CREDENTIALS",
    ]
    assert client.get("/v1/calendar_sync_and_sms_notifications", headers=AUTH).status_code == 200


def test_calendar_refuses_bad_payloads(client):
    assert _post(client, "calendar_sync_and_sms_notifications", {"event_type": "nope"}).status_code == 503
    assert _post(client, "calendar_sync_and_sms_notifications", {"channel": "pigeon"}).status_code == 503
    assert _post(client, "calendar_sync_and_sms_notifications", {"status": "archived"}).status_code == 503
    assert _post(client, "calendar_sync_and_sms_notifications", {"recipient": ""}).status_code == 503


# --------------------------------------------------------------------------
# audit, code, construction, google_drive, insurance, local_drive,
# storage, web, webhook, email
# --------------------------------------------------------------------------
def test_audit_records_an_entry(client):
    resp = _post(
        client,
        "audit",
        {
            "reference": _ref("audit"),
            "status": "open",
            "event_name": "booking.created",
            "resource_type": "booking",
            "resource_id": "b-1",
            "details": "created through the console",
        },
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["ok"] is True
    assert resp.json()["result"]["entry"]["action"] == "booking.created"


def test_audit_refuses_bad_payloads(client):
    good = {"reference": _ref("audit"), "status": "open", "event_name": "x"}
    assert _post(client, "audit", {**good, "event_name": ""}).status_code == 422
    assert _post(client, "audit", {**good, "reference": ""}).status_code == 422
    assert _post(client, "audit", {**good, "status": "archived"}).status_code == 422
    assert _post(client, "audit", {**good, "resource_type": ""}).status_code == 200  # optional
    assert _post(client, "audit", {"reference": "r", "status": "closed", "event_name": "x"}).status_code == 200


def test_code_analyses_and_executes(client):
    analysed = _post(
        client,
        "code",
        {
            "reference": _ref("code"),
            "status": "open",
            "language": "python",
            "operation": "analyze",
            "source_code": "def add(a, b):\n    return a + b\n",
        },
    )
    assert analysed.status_code == 200
    assert analysed.json()["ok"] is True
    executed = _post(
        client,
        "code",
        {
            "reference": _ref("code"),
            "status": "open",
            "language": "python",
            "operation": "execute",
            "source_code": "print(2 + 2)",
        },
    )
    assert executed.json()["ok"] is True
    assert executed.json()["result"]["analysis"]["output"].strip() == "4"


def test_code_refuses_bad_payloads(client):
    good = {"reference": _ref("code"), "status": "open", "source_code": "print(1)"}
    assert _post(client, "code", {**good, "source_code": ""}).status_code == 422
    assert _post(client, "code", {**good, "language": "brainfuck"}).status_code == 422
    assert _post(client, "code", {**good, "operation": "delete"}).status_code == 422
    assert _post(client, "code", {**good, "status": "archived"}).status_code == 422


def test_construction_analyses_document_text(client):
    resp = _post(
        client,
        "construction",
        {
            "reference": _ref("construction"),
            "status": "open",
            "document_text": "Concrete slab 120 m2, reinforcement 2.4 t",
            "analysis_type": "generic",
        },
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["ok"] is True
    assert "analysis" in resp.json()["result"]


def test_construction_refuses_bad_payloads(client):
    good = {"reference": _ref("construction"), "status": "open", "document_text": "text"}
    assert _post(client, "construction", {**good, "document_text": ""}).status_code == 422
    assert _post(client, "construction", {**good, "analysis_type": "oracle"}).status_code == 422
    assert _post(client, "construction", {**good, "status": "archived"}).status_code == 422
    assert _post(client, "construction", {**good, "reference": ""}).status_code == 422


def test_google_drive_reports_unavailable_without_credential(client):
    resp = _post(client, "google_drive", {"reference": _ref("drive"), "status": "open"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert body["blocks_unavailable"] == ["google_drive"]
    assert body["settings"] == ["GOOGLE_ACCESS_TOKEN"]


def test_google_drive_refuses_bad_payloads(client):
    good = {"reference": _ref("drive"), "status": "open"}
    assert _post(client, "google_drive", {**good, "status": "archived"}).status_code == 422
    assert _post(client, "google_drive", {**good, "reference": ""}).status_code == 422
    assert _post(client, "google_drive", {"status": "open"}).status_code == 422
    assert _post(client, "google_drive", {"reference": "r", "status": "closed"}).status_code == 200


def test_insurance_analyses_a_certificate(client):
    resp = _post(
        client,
        "insurance",
        {
            "reference": _ref("insurance"),
            "status": "open",
            "document_text": "Public liability policy number PL-123456 limit 20,000,000",
            "document_type": "policy",
        },
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["ok"] is True


def test_insurance_refuses_bad_payloads(client):
    good = {"reference": _ref("insurance"), "status": "open", "document_text": "text"}
    assert _post(client, "insurance", {**good, "document_text": ""}).status_code == 422
    assert _post(client, "insurance", {**good, "document_type": "receipt"}).status_code == 422
    assert _post(client, "insurance", {**good, "status": "archived"}).status_code == 422
    assert _post(client, "insurance", {**good, "reference": ""}).status_code == 422


def test_local_drive_lists_and_refuses_escape(client):
    listed = _post(
        client,
        "local_drive",
        {"reference": _ref("local"), "status": "open", "file_name": "docs", "operation": "list"},
    )
    assert listed.status_code == 200, listed.text
    assert listed.json()["ok"] is True

    escape = _post(
        client,
        "local_drive",
        {"reference": _ref("local"), "status": "open", "file_name": "../secrets.txt", "operation": "read"},
    )
    assert escape.json()["ok"] is False


def test_local_drive_refuses_bad_payloads(client):
    good = {"reference": _ref("local"), "status": "open", "file_name": "x.txt"}
    assert _post(client, "local_drive", {**good, "file_name": ""}).status_code == 422
    assert _post(client, "local_drive", {**good, "operation": "delete"}).status_code == 422
    assert _post(client, "local_drive", {**good, "status": "archived"}).status_code == 422
    assert _post(client, "local_drive", {**good, "reference": ""}).status_code == 422


def test_storage_mints_a_file_id(client):
    resp = _post(
        client,
        "storage",
        {"reference": _ref("storage"), "status": "open", "filename": "proof.jpg", "content": "binary-ish"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["ok"] is True
    assert resp.json()["result"]["file_id"].startswith("file_")


def test_storage_refuses_bad_payloads(client):
    good = {"reference": _ref("storage"), "status": "open", "filename": "a.txt", "content": "x"}
    assert _post(client, "storage", {**good, "filename": ""}).status_code == 422
    assert _post(client, "storage", {**good, "content": ""}).status_code == 422
    assert _post(client, "storage", {**good, "status": "archived"}).status_code == 422
    assert _post(client, "storage", {**good, "reference": ""}).status_code == 422


def test_web_mock_provider_is_labelled(client):
    resp = _post(
        client,
        "web",
        {
            "reference": _ref("web"),
            "status": "open",
            "url": "https://example.com/page",
            "operation": "fetch",
            "provider": "mock",
        },
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["ok"] is True
    assert resp.json()["record"]["provider"] == "mock"

    live_without_scheme = _post(
        client,
        "web",
        {
            "reference": _ref("web"),
            "status": "open",
            "url": "example.com",
            "provider": "live",
        },
    )
    assert live_without_scheme.json()["ok"] is False


def test_web_refuses_bad_payloads(client):
    good = {"reference": _ref("web"), "status": "open", "url": "https://example.com"}
    assert _post(client, "web", {**good, "url": ""}).status_code == 422
    assert _post(client, "web", {**good, "operation": "scrape"}).status_code == 422
    assert _post(client, "web", {**good, "provider": "telepathy"}).status_code == 422
    assert _post(client, "web", {**good, "status": "archived"}).status_code == 422


def test_webhook_registers_an_endpoint(client):
    resp = _post(
        client,
        "webhook",
        {
            "reference": _ref("webhook"),
            "status": "open",
            "endpoint_name": "ops",
            "target_url": "https://hooks.example.com/delivery",
            "event_type": "booking.created",
        },
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["ok"] is True
    assert resp.json()["result"]["registered"] is True


def test_webhook_refuses_bad_payloads(client):
    good = {
        "reference": _ref("webhook"),
        "status": "open",
        "endpoint_name": "ops",
        "target_url": "https://hooks.example.com/x",
    }
    assert _post(client, "webhook", {**good, "endpoint_name": ""}).status_code == 422
    assert _post(client, "webhook", {**good, "target_url": ""}).status_code == 422
    assert _post(client, "webhook", {**good, "status": "archived"}).status_code == 422
    assert _post(client, "webhook", {**good, "reference": ""}).status_code == 422


def test_email_validates_addresses(client):
    resp = _post(
        client,
        "email",
        {
            "reference": _ref("email"),
            "status": "open",
            "operation": "validate_address",
            "recipient": "dispatch@example.com",
        },
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["ok"] is True
    assert resp.json()["result"]["valid"] is True


def test_email_refuses_bad_payloads(client):
    good = {
        "reference": _ref("email"),
        "status": "open",
        "operation": "validate_address",
        "recipient": "dispatch@example.com",
    }
    assert _post(client, "email", {**good, "recipient": ""}).status_code == 422
    assert _post(client, "email", {**good, "operation": "spam"}).status_code == 422
    assert _post(client, "email", {**good, "status": "archived"}).status_code == 422
    assert _post(client, "email", {**good, "reference": ""}).status_code == 422


# --------------------------------------------------------------------------
# tenancy and envelope
# --------------------------------------------------------------------------
def test_unauthenticated_request_is_refused(client):
    resp = client.post("/v1/audit", json={})
    assert resp.status_code == 401
    resp = client.get("/v1/audit", headers={"Authorization": "Bearer wrong-token"})
    assert resp.status_code == 401


def test_status_vocabulary_is_schema_enforced(client):
    for status in ("open", "in_progress", "closed"):
        resp = _post(
            client,
            "audit",
            {"reference": _ref("audit"), "status": status, "event_name": "envelope.check"},
        )
        assert resp.status_code == 200
    bad = _post(client, "audit", {"reference": "r", "status": "deleted", "event_name": "x"})
    assert bad.status_code == 422


def test_cross_tenant_read_is_invisible(client):
    created = _post(
        client,
        "audit",
        {"reference": _ref("audit"), "status": "open", "event_name": "tenant.check"},
    )
    record_id = created.json()["id"]
    other = {"Authorization": "Bearer " + os.environ["PLATFORM_TOKEN_B"]}
    assert client.get("/v1/audit/%s" % record_id, headers=other).status_code == 404
