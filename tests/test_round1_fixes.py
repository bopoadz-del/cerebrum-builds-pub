"""Regression tests for the round-1 fixes: object-shaped profiles, resubmit on
any owned certificate, award after admin review by a multi-role user, text
formula in answers, customer/contractor on invoices and the paid invoice route.
"""

from __future__ import annotations

from tests.conftest import auth_headers, job_payload, signup


def _single_user(client):
    resp = signup(client, "sample@handy.ae", ["customer", "contractor", "admin"], "Sample User",
                  password="S3curePass!")
    assert resp.status_code == 200, resp.text
    profiles = resp.json()["profiles"]
    assert isinstance(profiles, dict) and set(profiles) == {"customer", "contractor", "admin"}
    return auth_headers(client, "sample@handy.ae", password="S3curePass!")


def test_multi_role_user_can_upload_review_and_award(client):
    headers = _single_user(client)
    me = client.get("/v1/auth/me", headers=headers)
    assert me.status_code == 200
    assert isinstance(me.json()["profiles"], dict)

    job = client.post("/v1/jobs", json=job_payload(budget_aed=500.0), headers=headers)
    assert job.status_code == 200, job.text
    job_id = job.json()["job_id"]

    cert = client.post(
        "/v1/certificates", headers=headers,
        files={"document": ("license.pdf", b"Handy plumbing trade licence - Dubai DED", "application/pdf")},
        data={"trade_category": "plumbing", "certificate_type": "trade_license",
              "certificate_number": "DED-12345", "expires_on": "2035-12-31"},
    )
    assert cert.status_code == 200, cert.text
    cert_id = cert.json()["certificate_id"]
    review = client.post(f"/v1/certificates/{cert_id}/review",
                         json={"decision": "approved", "reason": "Verified licence"}, headers=headers)
    assert review.status_code == 200, review.text

    # Resubmitting an approved certificate issues a new version and keeps approval.
    resubmit = client.post(
        f"/v1/certificates/{cert_id}/resubmit", headers=headers,
        files={"document": ("license-v2.pdf", b"Corrected plumbing trade licence - DED", "application/pdf")},
    )
    assert resubmit.status_code == 200, resubmit.text
    assert resubmit.json()["version"] == 2
    assert resubmit.json()["status"] == "approved"

    bid = client.post(f"/v1/jobs/{job_id}/bids",
                      json={"amount_aed": 450.0, "currency": "AED", "duration_days": 2},
                      headers=headers)
    assert bid.status_code == 200, bid.text
    award = client.post(f"/v1/jobs/{job_id}/award", json={"bid_id": bid.json()["bid_id"]},
                        headers=headers)
    assert award.status_code == 200, award.text
    assert award.json()["status"] == "awarded"


def test_invoice_carries_customer_and_contractor_and_paid_route_returns_issue(client):
    headers = _single_user(client)
    job = client.post("/v1/jobs", json=job_payload(budget_aed=500.0), headers=headers)
    job_id = job.json()["job_id"]
    cert = client.post(
        "/v1/certificates", headers=headers,
        files={"document": ("license.pdf", b"Handy plumbing trade licence - Dubai DED", "application/pdf")},
        data={"trade_category": "plumbing", "certificate_type": "trade_license",
              "certificate_number": "DED-54321", "expires_on": "2035-12-31"},
    )
    cert_id = cert.json()["certificate_id"]
    assert client.post(f"/v1/certificates/{cert_id}/review",
                       json={"decision": "approved", "reason": "Verified"}, headers=headers).status_code == 200
    bid = client.post(f"/v1/jobs/{job_id}/bids",
                      json={"amount_aed": 450.0, "currency": "AED", "duration_days": 2}, headers=headers)
    bid_id = bid.json()["bid_id"]
    assert client.post(f"/v1/jobs/{job_id}/award", json={"bid_id": bid_id}, headers=headers).status_code == 200
    assert client.post(f"/v1/jobs/{job_id}/start", headers=headers).status_code == 200
    assert client.post(f"/v1/jobs/{job_id}/mark-done",
                       json={"completion_note": "Customer confirms the work is complete"},
                       headers=headers).status_code == 200
    release = client.post(f"/v1/jobs/{job_id}/release", headers=headers)
    assert release.status_code == 200, release.text

    invoice = client.get(f"/v1/jobs/{job_id}/invoice", headers=headers)
    assert invoice.status_code == 200, invoice.text
    body = invoice.json()
    assert body["customer_name"] == "Sample User"
    assert body["contractor_name"] == "Sample User"
    assert body["customer_profile_id"] and body["contractor_profile_id"]

    # On a paid job the immutable invoice is returned as issued, not re-generated.
    again = client.post(f"/v1/jobs/{job_id}/invoices", json={"kind": "award"}, headers=headers)
    assert again.status_code == 200, again.text
    assert again.json()["invoice_id"] == body["invoice_id"]
    assert again.json()["version"] == body["version"]


def test_answers_formula_is_text(client):
    headers = _single_user(client)
    resp = client.post("/v1/answers",
                       json={"question": "What are the platform fee and VAT on a 500 AED job?"},
                       headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert isinstance(body["formula"], str)
    assert "5.00%" in body["formula"]
    assert "22.50" in body["formula"] or "25.00" in body["formula"]


def test_page_locks_job_edit_after_close(client):
    page = client.get("/")
    assert page.status_code == 200
    html = page.text
    # The edit form starts hidden and is only revealed for an open job owned by the customer.
    assert '<details id="job-edit-details" hidden>' in html
    assert "function canEditJob(job)" in html
    assert 'job.status !== "open"' in html
    assert "(canEditJob(j) ?" in html
    assert "editDetails.hidden = !editable" in html
