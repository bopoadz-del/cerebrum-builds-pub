"""Counter-cases: the platform refuses what the brief says it must refuse."""

from __future__ import annotations

import os

import pytest

AUTH = {"Authorization": "Bearer " + os.environ.get("PLATFORM_TOKEN", "")}
TENANT_B = {"Authorization": "Bearer " + os.environ.get("PLATFORM_TOKEN_B", "")}


def _list(client, capability, headers):
    return client.get("/v1/" + capability, headers=headers)


def _post(client, capability, body, headers):
    return client.post("/v1/" + capability, json=body, headers=headers)


def test_subcontractor_profiles_and_service_menu_counter_cases(client):
    assert _list(client, "subcontractor_profiles_and_service_menu", {}).status_code == 401
    assert _post(client, "subcontractor_profiles_and_service_menu", {"reference": "x", "status": "bogus"}, AUTH).status_code == 422
    assert _post(client, "subcontractor_profiles_and_service_menu", {"status": "open"}, AUTH).status_code == 422
    assert client.get("/v1/subcontractor_profiles_and_service_menu/missing", headers=AUTH).status_code == 404


def test_suburb_coverage_and_availability_counter_cases(client):
    assert _list(client, "suburb_coverage_and_availability", {}).status_code == 401
    assert _post(client, "suburb_coverage_and_availability", {"reference": "x", "status": "bogus"}, AUTH).status_code == 422
    assert _post(client, "suburb_coverage_and_availability", {"status": "open"}, AUTH).status_code == 422
    assert client.get("/v1/suburb_coverage_and_availability/missing", headers=AUTH).status_code == 404


def test_booking_search_and_lifecycle_counter_cases(client):
    assert _list(client, "booking_search_and_lifecycle", {}).status_code == 401
    assert _post(client, "booking_search_and_lifecycle", {"reference": "x", "status": "bogus"}, AUTH).status_code == 422
    assert _post(client, "booking_search_and_lifecycle", {"status": "open"}, AUTH).status_code == 422
    assert client.get("/v1/booking_search_and_lifecycle/missing", headers=AUTH).status_code == 404


def test_escrow_payments_and_commission_split_counter_cases(client):
    assert _list(client, "escrow_payments_and_commission_split", {}).status_code == 401
    assert client.get("/v1/escrow_payments_and_commission_split/missing", headers=AUTH).status_code == 404
    assert client.get("/v1/escrow_payments_and_commission_split/missing", headers=TENANT_B).status_code == 404
    assert _post(client, "escrow_payments_and_commission_split", {"status": "bogus"}, {}).status_code == 401


def test_compliance_certification_and_audit_counter_cases(client):
    assert _list(client, "compliance_certification_and_audit", {}).status_code == 401
    assert _post(client, "compliance_certification_and_audit", {"reference": "x", "status": "bogus"}, AUTH).status_code == 422
    assert _post(client, "compliance_certification_and_audit", {"status": "open"}, AUTH).status_code == 422
    assert client.get("/v1/compliance_certification_and_audit/missing", headers=AUTH).status_code == 404


def test_disputes_cases_and_customer_blocking_counter_cases(client):
    assert _list(client, "disputes_cases_and_customer_blocking", {}).status_code == 401
    assert _post(client, "disputes_cases_and_customer_blocking", {"reference": "x", "status": "bogus"}, AUTH).status_code == 422
    assert _post(client, "disputes_cases_and_customer_blocking", {"status": "open"}, AUTH).status_code == 422
    assert client.get("/v1/disputes_cases_and_customer_blocking/missing", headers=AUTH).status_code == 404


def test_notifications_and_integrations_counter_cases(client):
    assert _list(client, "notifications_and_integrations", {}).status_code == 401
    assert client.get("/v1/notifications_and_integrations/missing", headers=AUTH).status_code == 404
    assert client.get("/v1/notifications_and_integrations/missing", headers=TENANT_B).status_code == 404
    assert _post(client, "notifications_and_integrations", {"status": "bogus"}, {}).status_code == 401


def test_admin_dashboard_and_roles_counter_cases(client):
    assert _list(client, "admin_dashboard_and_roles", {}).status_code == 401
    assert _post(client, "admin_dashboard_and_roles", {"reference": "x", "status": "bogus"}, AUTH).status_code == 422
    assert _post(client, "admin_dashboard_and_roles", {"status": "open"}, AUTH).status_code == 422
    assert client.get("/v1/admin_dashboard_and_roles/missing", headers=AUTH).status_code == 404


def test_audit_counter_cases(client):
    assert _list(client, "audit", {}).status_code == 401
    assert _post(client, "audit", {"reference": "x", "status": "bogus"}, AUTH).status_code == 422
    assert _post(client, "audit", {"status": "open"}, AUTH).status_code == 422
    assert client.get("/v1/audit/missing", headers=AUTH).status_code == 404


def test_audit_chain_counter_cases(client):
    assert _list(client, "audit_chain", {}).status_code == 401
    assert _post(client, "audit_chain", {"reference": "x", "status": "bogus"}, AUTH).status_code == 422
    assert _post(client, "audit_chain", {"status": "open"}, AUTH).status_code == 422
    assert client.get("/v1/audit_chain/missing", headers=AUTH).status_code == 404


def test_code_counter_cases(client):
    assert _list(client, "code", {}).status_code == 401
    assert _post(client, "code", {"reference": "x", "status": "bogus"}, AUTH).status_code == 422
    assert _post(client, "code", {"status": "open"}, AUTH).status_code == 422
    assert client.get("/v1/code/missing", headers=AUTH).status_code == 404


def test_config_counter_cases(client):
    assert _list(client, "config", {}).status_code == 401
    assert _post(client, "config", {"reference": "x", "status": "bogus"}, AUTH).status_code == 422
    assert _post(client, "config", {"status": "open"}, AUTH).status_code == 422
    assert client.get("/v1/config/missing", headers=AUTH).status_code == 404


def test_dashboard_counter_cases(client):
    assert _list(client, "dashboard", {}).status_code == 401
    assert _post(client, "dashboard", {"reference": "x", "status": "bogus"}, AUTH).status_code == 422
    assert _post(client, "dashboard", {"status": "open"}, AUTH).status_code == 422
    assert client.get("/v1/dashboard/missing", headers=AUTH).status_code == 404


def test_email_counter_cases(client):
    assert _list(client, "email", {}).status_code == 401
    assert _post(client, "email", {"reference": "x", "status": "bogus"}, AUTH).status_code == 422
    assert _post(client, "email", {"status": "open"}, AUTH).status_code == 422
    assert client.get("/v1/email/missing", headers=AUTH).status_code == 404


def test_google_drive_counter_cases(client):
    assert _list(client, "google_drive", {}).status_code == 401
    assert _post(client, "google_drive", {"reference": "x", "status": "bogus"}, AUTH).status_code == 422
    assert _post(client, "google_drive", {"status": "open"}, AUTH).status_code == 422
    assert client.get("/v1/google_drive/missing", headers=AUTH).status_code == 404


def test_insurance_counter_cases(client):
    assert _list(client, "insurance", {}).status_code == 401
    assert _post(client, "insurance", {"reference": "x", "status": "bogus"}, AUTH).status_code == 422
    assert _post(client, "insurance", {"status": "open"}, AUTH).status_code == 422
    assert client.get("/v1/insurance/missing", headers=AUTH).status_code == 404


def test_payment_escrow_counter_cases(client):
    assert _list(client, "payment_escrow", {}).status_code == 401
    assert _post(client, "payment_escrow", {"reference": "x", "status": "bogus"}, AUTH).status_code == 422
    assert _post(client, "payment_escrow", {"status": "open"}, AUTH).status_code == 422
    assert client.get("/v1/payment_escrow/missing", headers=AUTH).status_code == 404


def test_review_counter_cases(client):
    assert _list(client, "review", {}).status_code == 401
    assert _post(client, "review", {"reference": "x", "status": "bogus"}, AUTH).status_code == 422
    assert _post(client, "review", {"status": "open"}, AUTH).status_code == 422
    assert client.get("/v1/review/missing", headers=AUTH).status_code == 404


def test_search_counter_cases(client):
    assert _list(client, "search", {}).status_code == 401
    assert _post(client, "search", {"reference": "x", "status": "bogus"}, AUTH).status_code == 422
    assert _post(client, "search", {"status": "open"}, AUTH).status_code == 422
    assert client.get("/v1/search/missing", headers=AUTH).status_code == 404


def test_version_counter_cases(client):
    assert _list(client, "version", {}).status_code == 401
    assert _post(client, "version", {"reference": "x", "status": "bogus"}, AUTH).status_code == 422
    assert _post(client, "version", {"status": "open"}, AUTH).status_code == 422
    assert client.get("/v1/version/missing", headers=AUTH).status_code == 404


def test_local_drive_counter_cases(client):
    assert _list(client, "local_drive", {}).status_code == 401
    assert _post(client, "local_drive", {"reference": "x", "status": "bogus"}, AUTH).status_code == 422
    assert _post(client, "local_drive", {"status": "open"}, AUTH).status_code == 422
    assert client.get("/v1/local_drive/missing", headers=AUTH).status_code == 404


def test_webhook_counter_cases(client):
    assert _list(client, "webhook", {}).status_code == 401
    assert _post(client, "webhook", {"reference": "x", "status": "bogus"}, AUTH).status_code == 422
    assert _post(client, "webhook", {"status": "open"}, AUTH).status_code == 422
    assert client.get("/v1/webhook/missing", headers=AUTH).status_code == 404


def test_cross_tenant_record_is_invisible(client):
    created = _post(
        client,
        "audit",
        {"reference": "tenant-b-only", "status": "open", "actor": "b"},
        TENANT_B,
    )
    assert created.status_code == 200
    record_id = created.json()["id"]
    assert client.get("/v1/audit/" + record_id, headers=AUTH).status_code == 404
    assert client.get("/v1/audit/" + record_id, headers=TENANT_B).status_code == 200


def test_non_object_body_is_refused(client):
    assert client.post("/v1/subcontractor_profiles_and_service_menu", json=["not", "object"], headers=AUTH).status_code == 422
