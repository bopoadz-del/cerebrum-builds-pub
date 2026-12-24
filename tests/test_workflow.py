"""Full workflow tests on an isolated data folder: jobs, bids, certificates,
award, hold, start, mark-done, release, invoice and correction, exports, audit
chain, cancellation refund, tax-inclusive pricing, isolation and notifications.
"""

from __future__ import annotations

import base64
import hashlib
import sqlite3

from tests.conftest import (
    TEST_PASSWORD,
    auth_headers,
    job_payload,
    setup_actors,
    signup,
)


def _approve_certificate(client, admin_headers, contractor_headers, *, trade="plumbing",
                         cert_type="trade_license", number="DED-12345",
                         content=b"Handy plumbing trade licence - Dubai DED - valid until 2035"):
    upload = client.post(
        "/v1/certificates",
        headers=contractor_headers,
        files={"document": ("license.pdf", content, "application/pdf")},
        data={"trade_category": trade, "certificate_type": cert_type,
              "certificate_number": number, "expires_on": "2035-12-31"},
    )
    assert upload.status_code == 200, upload.text
    cert_id = upload.json()["certificate_id"]
    review = client.post(f"/v1/certificates/{cert_id}/review",
                         json={"decision": "approved", "reason": "Verified licence"},
                         headers=admin_headers)
    assert review.status_code == 200, review.text
    return cert_id


def test_full_job_bid_certificate_award_payment_invoice_export_audit_chain(client, env):
    actors = setup_actors(client)
    admin, customer, contractor = actors["admin"], actors["customer"], actors["contractor"]

    # A second contractor and a second customer for isolation checks.
    assert signup(client, "contractor2@handy.ae", ["contractor"], "Contractor Two").status_code == 200
    assert signup(client, "customer2@handy.ae", ["customer"], "Customer Two").status_code == 200
    contractor2 = auth_headers(client, "contractor2@handy.ae")
    customer2 = auth_headers(client, "customer2@handy.ae")

    # --- job posting ---
    job_resp = client.post("/v1/jobs", json=job_payload(budget_aed=500.0), headers=customer)
    assert job_resp.status_code == 200, job_resp.text
    job = job_resp.json()
    job_id = job["job_id"]
    assert job["status"] == "open"
    assert job["agreed_price_aed"] is None
    assert job["currency"] == "AED"
    assert job["customer_name"] == "Customer One"

    # Another customer cannot see the job at all.
    assert client.get(f"/v1/jobs/{job_id}", headers=customer2).status_code == 404
    assert client.get(f"/v1/jobs/{job_id}/bids", headers=customer2).status_code == 404
    assert client.get("/v1/jobs", headers=customer2).json() == []

    # Contractor cannot post a job; customer cannot bid.
    assert client.post("/v1/jobs", json=job_payload(), headers=contractor).status_code == 403
    assert client.post(f"/v1/jobs/{job_id}/bids",
                       json={"amount_aed": 400, "currency": "AED", "duration_days": 1},
                       headers=customer).status_code == 403

    # --- bids (validation, one active bid, ranking) ---
    for bad in ({"amount_aed": 0, "currency": "AED", "duration_days": 1},
                {"amount_aed": -5, "currency": "AED", "duration_days": 1},
                {"amount_aed": "abc", "currency": "AED", "duration_days": 1},
                {"amount_aed": 10.005, "currency": "AED", "duration_days": 1},
                {"amount_aed": 100, "currency": "USD", "duration_days": 1}):
        refused = client.post(f"/v1/jobs/{job_id}/bids", json=bad, headers=contractor)
        assert refused.status_code == 422, (bad, refused.text)

    bid1 = client.post(f"/v1/jobs/{job_id}/bids",
                       json={"amount_aed": 450.0, "currency": "AED", "duration_days": 2,
                             "note": "Can start tomorrow"},
                       headers=contractor)
    assert bid1.status_code == 200, bid1.text
    bid1_id = bid1.json()["bid_id"]
    assert bid1.json()["status"] == "active"
    assert bid1.json()["contractor_name"] == "Contractor One"

    duplicate = client.post(f"/v1/jobs/{job_id}/bids",
                            json={"amount_aed": 440.0, "currency": "AED", "duration_days": 2},
                            headers=contractor)
    assert duplicate.status_code == 409

    bid2 = client.post(f"/v1/jobs/{job_id}/bids",
                       json={"amount_aed": 400.0, "currency": "AED", "duration_days": 3},
                       headers=contractor2)
    assert bid2.status_code == 200, bid2.text
    bid2_id = bid2.json()["bid_id"]

    # Edit own active bid works; another contractor's bid is invisible.
    edited = client.patch(f"/v1/bids/{bid1_id}",
                          json={"amount_aed": 450.0, "currency": "AED", "duration_days": 2,
                                "note": "Updated availability"}, headers=contractor)
    assert edited.status_code == 200, edited.text
    assert client.patch(f"/v1/bids/{bid1_id}",
                        json={"amount_aed": 1, "currency": "AED"}, headers=contractor2).status_code == 404

    owner_view = client.get(f"/v1/jobs/{job_id}/bids", headers=customer)
    assert owner_view.status_code == 200
    assert len(owner_view.json()) == 2
    assert owner_view.json()[0]["bid_id"] == bid2_id  # lower amount ranked first
    own_view = client.get(f"/v1/jobs/{job_id}/bids", headers=contractor2)
    assert [b["bid_id"] for b in own_view.json()] == [bid2_id]

    # --- certificate gate: award refused before approval, naming the gap ---
    blocked = client.post(f"/v1/jobs/{job_id}/award", json={"bid_id": bid1_id}, headers=customer)
    assert blocked.status_code == 409
    assert "trade_license" in blocked.text

    # Original certificate hash is a real SHA-256 of the uploaded file.
    raw_doc = b"Handy plumbing trade licence - Dubai DED - valid until 2035"
    cert_id = _approve_certificate(client, admin, contractor, content=raw_doc)
    cert_detail = client.get(f"/v1/certificates/{cert_id}", headers=admin)
    assert cert_detail.status_code == 200
    assert cert_detail.json()["document_sha256"] == hashlib.sha256(raw_doc).hexdigest()
    assert "DED" in (cert_detail.json()["document_text"] or "")
    # Another contractor cannot read it.
    assert client.get(f"/v1/certificates/{cert_id}", headers=contractor2).status_code == 404
    # Admin cannot award on a customer's behalf (admin-only user has no customer party).
    assert client.post(f"/v1/jobs/{job_id}/award", json={"bid_id": bid1_id}, headers=admin).status_code == 403

    # --- award ---
    awarded = client.post(f"/v1/jobs/{job_id}/award", json={"bid_id": bid1_id}, headers=customer)
    assert awarded.status_code == 200, awarded.text
    award_body = awarded.json()
    hold_id = award_body["hold_id"]
    assert award_body["status"] == "awarded"
    assert award_body["agreed_price_aed"] == 450.0
    assert award_body["fee_aed"] == 22.5       # 5% of 450
    assert award_body["vat_aed"] == 22.5       # 5% of the whole 450, not of the fee
    assert award_body["contractor_net_aed"] == 427.5
    assert award_body["currency"] == "AED"

    after_award = client.get(f"/v1/jobs/{job_id}", headers=customer).json()
    assert after_award["status"] == "awarded"
    assert after_award["agreed_price_aed"] == 450.0
    assert after_award["fee_aed"] == 22.5
    assert after_award["vat_aed"] == 22.5
    assert after_award["contractor_net_aed"] == 427.5
    assert after_award["contractor_name"] == "Contractor One"

    # Other bids closed as rejected for good; no new bids on an awarded job.
    statuses = {b["bid_id"]: b["status"] for b in client.get(f"/v1/jobs/{job_id}/bids", headers=customer).json()}
    assert statuses == {bid1_id: "awarded", bid2_id: "rejected"}
    assert client.patch(f"/v1/bids/{bid2_id}", json={"amount_aed": 350, "currency": "AED"},
                        headers=contractor2).status_code == 409
    assert client.delete(f"/v1/bids/{bid2_id}", headers=contractor2).status_code == 409
    assert client.post(f"/v1/jobs/{job_id}/bids",
                       json={"amount_aed": 300, "currency": "AED", "duration_days": 1},
                       headers=contractor2).status_code == 409

    # --- lifecycle: start -> mark done -> release ---
    assert client.post(f"/v1/jobs/{job_id}/release", headers=customer).status_code == 409
    assert client.post(f"/v1/jobs/{job_id}/mark-done", json={"completion_note": "done"},
                       headers=customer).status_code == 409
    assert client.post(f"/v1/jobs/{job_id}/start", headers=customer).status_code == 403
    assert client.post(f"/v1/jobs/{job_id}/start", headers=contractor2).status_code == 404
    started = client.post(f"/v1/jobs/{job_id}/start", headers=contractor)
    assert started.status_code == 200, started.text
    assert started.json()["status"] == "in_progress"
    assert client.post(f"/v1/jobs/{job_id}/mark-done", json={"completion_note": "done"},
                       headers=contractor).status_code == 403
    assert client.post(f"/v1/jobs/{job_id}/release", headers=customer).status_code == 409
    missing_note = client.post(f"/v1/jobs/{job_id}/mark-done", json={}, headers=customer)
    assert missing_note.status_code == 422 and "completion_note" in missing_note.text
    marked = client.post(f"/v1/jobs/{job_id}/mark-done",
                         json={"completion_note": "Customer inspected and confirms the work is complete"},
                         headers=customer)
    assert marked.status_code == 200
    assert marked.json()["status"] == "marked_done"

    released = client.post(f"/v1/jobs/{job_id}/release", headers=customer)
    assert released.status_code == 200, released.text
    release_body = released.json()
    assert release_body["status"] == "paid"
    assert release_body["contractor_net_aed"] == 427.5
    assert release_body["fee_aed"] == 22.5
    assert release_body["vat_aed"] == 22.5
    assert release_body["release_id"]
    second = client.post(f"/v1/jobs/{job_id}/release", headers=customer)
    assert second.status_code == 409

    # --- ledger: three separate release lines, hold untouched; payouts ---
    ledger_resp = client.get("/v1/ledger", headers=admin)
    assert ledger_resp.status_code == 200
    lines = ledger_resp.json()
    by_type = {}
    for entry in lines:
        by_type.setdefault(entry["entry_type"], []).append(entry["amount_aed"])
    assert by_type["hold"] == [472.5]  # 450 + 22.5 VAT frozen at award
    assert by_type["release_contractor_net"] == [427.5]
    assert by_type["release_platform_fee"] == [22.5]
    assert by_type["release_vat"] == [22.5]
    assert round(sum(by_type["release_contractor_net"]) + sum(by_type["release_platform_fee"])
                 + sum(by_type["release_vat"]), 2) == 472.5
    # Customer cannot read the platform ledger; contractor reads own payouts.
    assert client.get("/v1/ledger", headers=customer).status_code == 403
    payouts = client.get("/v1/payouts", headers=contractor)
    assert payouts.status_code == 200
    assert any(p["entry_type"] == "release_contractor_net" and p["amount_aed"] == 427.5
               for p in payouts.json())
    assert client.get("/v1/payouts", headers=contractor2).json() == []

    # --- invoice generated on payment, immutable once paid ---
    invoice_resp = client.get(f"/v1/jobs/{job_id}/invoice", headers=customer)
    assert invoice_resp.status_code == 200, invoice_resp.text
    invoice = invoice_resp.json()
    invoice_id = invoice["invoice_id"]
    assert invoice["status"] == "paid"
    assert invoice["agreed_price_aed"] == 450.0
    assert invoice["fee_aed"] == 22.5
    assert invoice["vat_aed"] == 22.5
    assert invoice["contractor_net_aed"] == 427.5
    assert invoice["currency"] == "AED"
    assert "ROUND_HALF_UP" in invoice["rounding_rule"]
    assert client.get(f"/v1/invoices/{invoice_id}", headers=customer2).status_code == 404
    assert client.get(f"/v1/invoices/{invoice_id}", headers=contractor2).status_code == 404
    assert client.get(f"/v1/invoices/{invoice_id}", headers=contractor).status_code == 200

    # --- events recorded as failed email attempts (no SMTP configured here) ---
    notifications = client.get("/v1/admin/notifications", headers=admin)
    assert notifications.status_code == 200
    attempts = notifications.json()
    assert len(attempts) >= 3
    assert all(n["status"] == "failed" and n["sent"] is False for n in attempts)
    assert all("SMTP_URL" in (n["error"] or "") for n in attempts)

    # --- in-product answers with citations and code-computed formulas ---
    answer = client.post("/v1/answers",
                         json={"question": "What are the platform fee and VAT on my plumbing job?"},
                         headers=customer)
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert job_id in [c["id"] for c in body["citations"]]
    assert isinstance(body["formula"], str)
    assert "5.00%" in body["formula"]
    assert "22.50" in body["formula"]
    assert "22.50" in body["answer"]

    hold_answer = client.post("/v1/answers",
                              json={"question": "What does my payment hold cover?"},
                              headers=customer)
    assert hold_answer.status_code == 200
    assert hold_id in [c["id"] for c in hold_answer.json()["citations"]]
    assert "472.50" in hold_answer.json()["answer"]

    # Another customer's question cannot cite or describe this job.
    other_answer = client.post("/v1/answers",
                               json={"question": f"What is the state of {job_id}?"},
                               headers=customer2)
    assert other_answer.status_code == 200
    assert job_id not in [c["id"] for c in other_answer.json()["citations"]]

    # Missing certificates answer for a trade (contractor with no cert for delivery).
    cert_answer = client.post("/v1/answers",
                              json={"question": "Which certificates are still missing for delivery driving?"},
                              headers=contractor)
    assert cert_answer.status_code == 200
    assert "driving_licence" in cert_answer.json()["answer"]

    # --- invoice correction: new version, hold untouched, compensating lines ---
    assert client.post(f"/v1/invoices/{invoice_id}/correct",
                       json={"corrected_price_aed": 600.0, "reason": "nope"},
                       headers=contractor).status_code == 403
    same = client.post(f"/v1/invoices/{invoice_id}/correct",
                       json={"corrected_price_aed": 450.0, "reason": "same value"},
                       headers=admin)
    assert same.status_code == 422 and "corrected_price_aed" in same.text
    bad_money = client.post(f"/v1/invoices/{invoice_id}/correct",
                            json={"corrected_price_aed": 600.005, "reason": "bad"},
                            headers=admin)
    assert bad_money.status_code == 422 and "corrected_price_aed" in bad_money.text

    corrected = client.post(f"/v1/invoices/{invoice_id}/correct",
                            json={"corrected_price_aed": 600.0,
                                  "reason": "Corrected agreed price after written variation"},
                            headers=admin)
    assert corrected.status_code == 200, corrected.text
    corr = corrected.json()
    assert corr["version"] == 2
    assert corr["previous_invoice_id"] == invoice_id
    assert corr["hold_id"] == hold_id
    assert corr["original_price_aed"] == 450.0
    assert corr["corrected_price_aed"] == 600.0
    assert corr["delta_price_aed"] == 150.0
    assert corr["adjustment_fee_aed"] == 7.5
    assert corr["adjustment_vat_aed"] == 7.5
    assert corr["adjustment_net_aed"] == 142.5

    old_invoice = client.get(f"/v1/invoices/{invoice_id}", headers=admin).json()
    assert old_invoice["status"] == "superseded"
    new_invoice = client.get(f"/v1/jobs/{job_id}/invoice", headers=admin).json()
    assert new_invoice["invoice_id"] == corr["invoice_id"]
    assert new_invoice["agreed_price_aed"] == 600.0
    assert new_invoice["fee_aed"] == 30.0
    assert new_invoice["vat_aed"] == 30.0
    assert new_invoice["contractor_net_aed"] == 570.0

    job_totals = client.get(f"/v1/jobs/{job_id}", headers=customer).json()
    assert job_totals["agreed_price_aed"] == 600.0
    assert job_totals["fee_aed"] == 30.0
    assert job_totals["vat_aed"] == 30.0
    assert job_totals["contractor_net_aed"] == 570.0
    # The hold line is never edited; adjustment lines cite the same hold.
    entries_after = client.get("/v1/ledger", headers=admin).json()
    by_type_after = {}
    for entry in entries_after:
        by_type_after.setdefault(entry["entry_type"], []).append(entry["amount_aed"])
    assert by_type_after["hold"] == [472.5]
    assert by_type_after["adjustment_platform_fee"] == [7.5]
    assert by_type_after["adjustment_vat"] == [7.5]
    assert by_type_after["adjustment_contractor_net"] == [142.5]
    # Correcting the superseded version is refused.
    assert client.post(f"/v1/invoices/{invoice_id}/correct",
                       json={"corrected_price_aed": 500.0, "reason": "old"},
                       headers=admin).status_code == 409

    # --- close the paid job; a closed record takes no new work ---
    closed = client.post(f"/v1/jobs/{job_id}/close",
                         json={"reason": "Work completed and paid"}, headers=customer)
    assert closed.status_code == 200
    assert closed.json()["status"] == "closed"
    assert client.post(f"/v1/jobs/{job_id}/close",
                       json={"reason": "again"}, headers=customer).status_code == 409
    assert client.patch(f"/v1/jobs/{job_id}", json={"description": "changed"},
                        headers=customer).status_code == 409
    assert client.post(f"/v1/jobs/{job_id}/mark-done", json={"completion_note": "late"},
                       headers=customer).status_code == 409
    assert client.post(f"/v1/jobs/{job_id}/cancel", json={"reason": "late"},
                       headers=customer).status_code == 409

    # --- exports: CSV and real PDF, filters, role scoping, audit entries ---
    csv_export = client.get("/v1/exports?kind=invoices&format=csv", headers=customer)
    assert csv_export.status_code == 200, csv_export.text
    csv_body = csv_export.json()
    assert csv_body["media_type"] == "text/csv"
    assert csv_body["filename"].endswith(".csv")
    assert csv_body["row_count"] >= 1
    assert "AED" in csv_body["content"]
    assert "ROUND_HALF_UP" in csv_body["content"]
    assert corr["invoice_id"] in csv_body["content"]

    pdf_export = client.get("/v1/exports?kind=jobs&format=pdf&status=closed", headers=admin)
    assert pdf_export.status_code == 200, pdf_export.text
    pdf_body = pdf_export.json()
    assert pdf_body["media_type"] == "application/pdf"
    assert pdf_body["filename"].endswith(".pdf")
    assert pdf_body["row_count"] >= 1
    pdf_bytes = base64.b64decode(pdf_body["content"])
    assert pdf_bytes.startswith(b"%PDF")

    # Customer Two exports only their own records.
    second_job = client.post("/v1/jobs", json=job_payload(description="B private painting job",
                                                          trade_category="painting"),
                             headers=customer2)
    assert second_job.status_code == 200, second_job.text
    other_csv = client.get("/v1/exports?kind=jobs&format=csv", headers=customer2)
    assert other_csv.status_code == 200
    assert "B private painting job" in other_csv.json()["content"]
    assert job_id not in other_csv.json()["content"]
    assert "Leaking kitchen sink" not in other_csv.json()["content"]
    # Filter validation refuses fixed sets outside the set.
    bad_filter = client.get("/v1/exports?kind=jobs&format=xlsx", headers=customer)
    assert bad_filter.status_code == 422 and "format" in bad_filter.text
    missing_filter = client.get("/v1/exports?kind=jobs", headers=customer)
    assert missing_filter.status_code == 422 and "format" in missing_filter.text

    # --- audit trail: entries recorded, chain verifies, tampering is detected ---
    audit_resp = client.get("/v1/audit", headers=admin)
    assert audit_resp.status_code == 200
    entries = audit_resp.json()
    actions = {e["action"] for e in entries}
    for expected in ("job.created", "bid.created", "certificate.approved", "job.awarded",
                     "payment.released", "invoice.corrected", "job.closed", "export.invoices"):
        assert expected in actions, expected
    for entry in entries:
        assert entry["entry_hash"] and entry["prev_hash"]
    assert client.get("/v1/audit", headers=customer).status_code == 403
    filtered = client.get("/v1/audit?action=job.awarded", headers=admin).json()
    assert filtered and all(e["action"] == "job.awarded" for e in filtered)

    verify = client.get("/v1/audit/verify", headers=admin)
    assert verify.status_code == 200
    assert verify.json()["valid"] is True
    count = verify.json()["count"]
    assert count == len(entries)

    # Tamper with one stored entry; verification reports the first broken seq.
    db_path = env / "handy-data" / "handy.sqlite3"
    con = sqlite3.connect(str(db_path))
    con.execute("UPDATE audit SET after_json = ? WHERE audit_id = 1", ('{"tampered": true}',))
    con.commit()
    con.close()
    broken = client.get("/v1/audit/verify", headers=admin)
    assert broken.status_code == 200
    assert broken.json()["valid"] is False
    assert broken.json()["first_broken_seq"] == 1


def test_cancellation_refund_undoes_hold_fee_vat_and_invoice(client):
    actors = setup_actors(client)
    admin, customer, contractor = actors["admin"], actors["customer"], actors["contractor"]
    _approve_certificate(client, admin, contractor)

    job = client.post("/v1/jobs", json=job_payload(budget_aed=600.0), headers=customer).json()
    job_id = job["job_id"]
    bid = client.post(f"/v1/jobs/{job_id}/bids",
                      json={"amount_aed": 500.0, "currency": "AED", "duration_days": 2},
                      headers=contractor).json()
    awarded = client.post(f"/v1/jobs/{job_id}/award", json={"bid_id": bid["bid_id"]}, headers=customer)
    assert awarded.status_code == 200, awarded.text

    invoice = client.post(f"/v1/jobs/{job_id}/invoices", json={"kind": "award"}, headers=customer)
    assert invoice.status_code == 200, invoice.text
    invoice_id = invoice.json()["invoice_id"]

    cancelled = client.post(f"/v1/jobs/{job_id}/cancel",
                            json={"reason": "Customer cancelled before work started"},
                            headers=customer)
    assert cancelled.status_code == 200, cancelled.text
    body = cancelled.json()
    assert body["status"] == "cancelled"
    assert body["refund_status"] == "refunded"
    assert body["refund_amount_aed"] == 525.0  # 500 + 25 VAT refunded in full

    ledger = client.get("/v1/ledger", headers=admin).json()
    by_type = {}
    for entry in ledger:
        by_type.setdefault(entry["entry_type"], []).append(entry["amount_aed"])
    assert by_type["refund_contractor_net"] == [-475.0]
    assert by_type["refund_platform_fee"] == [-25.0]
    assert by_type["refund_vat"] == [-25.0]
    assert "release_contractor_net" not in by_type
    assert round(sum(sum(v) for v in by_type.values()), 2) == 0.0

    # The invoice produced is cancelled too and shows in exports.
    inv = client.get(f"/v1/invoices/{invoice_id}", headers=customer).json()
    assert inv["status"] == "cancelled"
    export_csv = client.get("/v1/exports?kind=invoices&format=csv", headers=admin).json()
    assert "cancelled" in export_csv["content"]

    # A cancelled job takes no new work and cannot be cancelled twice.
    assert client.post(f"/v1/jobs/{job_id}/cancel", json={"reason": "again"}, headers=customer).status_code == 409
    assert client.post(f"/v1/jobs/{job_id}/start", headers=contractor).status_code == 409
    assert client.post(f"/v1/jobs/{job_id}/bids",
                       json={"amount_aed": 450, "currency": "AED", "duration_days": 1},
                       headers=contractor).status_code == 409


def test_remove_open_job_and_tax_inclusive_pricing_and_revocation(client):
    actors = setup_actors(client)
    admin, customer, contractor = actors["admin"], actors["customer"], actors["contractor"]

    # Removing an open job with no bids cancels it; with a bid it is refused.
    removable = client.post("/v1/jobs", json=job_payload(description="Remove me"),
                            headers=customer).json()
    assert client.delete(f"/v1/jobs/{removable['job_id']}", headers=customer).json()["status"] == "cancelled"
    assert client.get(f"/v1/jobs/{removable['job_id']}", headers=customer).json()["status"] == "cancelled"

    # Tax-inclusive price: VAT is inside the whole price; fee on the job price.
    incl_job = client.post("/v1/jobs", json=job_payload(trade_category="painting",
                                                        description="Paint living room",
                                                        budget_aed=525.0, tax_inclusive=True),
                           headers=customer).json()
    incl_id = incl_job["job_id"]
    assert incl_job["tax_inclusive"] is True
    blocked = client.post(f"/v1/jobs/{incl_id}/bids",
                          json={"amount_aed": 525.0, "currency": "AED", "duration_days": 3},
                          headers=contractor)
    assert blocked.status_code == 200
    bid_id = blocked.json()["bid_id"]

    # Duplicate certificate number for the same contractor is refused, naming the field.
    cert = client.post("/v1/certificates", headers=contractor,
                       files={"document": ("license.pdf", b"Painting licence", "application/pdf")},
                       data={"trade_category": "painting", "certificate_type": "trade_license",
                             "certificate_number": "DED-777", "expires_on": "2035-12-31"})
    assert cert.status_code == 200, cert.text
    cert_id = cert.json()["certificate_id"]
    dup = client.post("/v1/certificates", headers=contractor,
                      files={"document": ("license2.pdf", b"Another", "application/pdf")},
                      data={"trade_category": "painting", "certificate_type": "trade_license",
                            "certificate_number": "DED-777", "expires_on": "2035-12-31"})
    assert dup.status_code == 422 and "certificate_number" in dup.text
    # Another contractor may use the same reference.
    signup(client, "contractor2@handy.ae", ["contractor"], "Contractor Two")
    contractor2 = auth_headers(client, "contractor2@handy.ae")
    other = client.post("/v1/certificates", headers=contractor2,
                        files={"document": ("license3.pdf", b"Third", "application/pdf")},
                        data={"trade_category": "painting", "certificate_type": "trade_license",
                              "certificate_number": "DED-777", "expires_on": "2035-12-31"})
    assert other.status_code == 200, other.text

    # Approve, award, revoke before a second job can be awarded.
    assert client.post(f"/v1/certificates/{cert_id}/review",
                       json={"decision": "approved", "reason": "verified"}, headers=admin).status_code == 200
    award = client.post(f"/v1/jobs/{incl_id}/award", json={"bid_id": bid_id}, headers=customer)
    assert award.status_code == 200, award.text
    body = award.json()
    assert body["agreed_price_aed"] == 525.0
    assert body["fee_aed"] == 26.25
    assert body["vat_aed"] == 25.0
    assert body["contractor_net_aed"] == 473.75

    # Start/mark-done/release keeps the frozen inclusive figures.
    assert client.post(f"/v1/jobs/{incl_id}/start", headers=contractor).status_code == 200
    assert client.post(f"/v1/jobs/{incl_id}/mark-done", json={"completion_note": "painted"},
                       headers=customer).status_code == 200
    released = client.post(f"/v1/jobs/{incl_id}/release", headers=customer)
    assert released.status_code == 200, released.text
    assert released.json()["contractor_net_aed"] == 473.75
    assert released.json()["fee_aed"] == 26.25
    assert released.json()["vat_aed"] == 25.0

    # Revoke approval: refused naming the gap, resubmit then re-approve works.
    no_reason = client.post(f"/v1/certificates/{cert_id}/revoke", json={}, headers=admin)
    assert no_reason.status_code == 422 and "reason" in no_reason.text
    revoked = client.post(f"/v1/certificates/{cert_id}/revoke",
                          json={"reason": "Licence suspended by authority"}, headers=admin)
    assert revoked.status_code == 200
    assert revoked.json()["status"] == "revoked"
    assert client.post(f"/v1/certificates/{cert_id}/revoke",
                       json={"reason": "again"}, headers=admin).status_code == 409

    second_job = client.post("/v1/jobs", json=job_payload(trade_category="painting",
                                                          description="Second painting job"),
                             headers=customer).json()
    second_id = second_job["job_id"]
    second_bid = client.post(f"/v1/jobs/{second_id}/bids",
                             json={"amount_aed": 300.0, "currency": "AED", "duration_days": 1},
                             headers=contractor).json()
    refused = client.post(f"/v1/jobs/{second_id}/award", json={"bid_id": second_bid["bid_id"]},
                          headers=customer)
    assert refused.status_code == 409
    assert "painting" in refused.text or "trade_license" in refused.text

    resubmit = client.post(f"/v1/certificates/{cert_id}/resubmit", headers=contractor,
                           files={"document": ("license-fixed.pdf", b"Corrected painting licence",
                                               "application/pdf")})
    assert resubmit.status_code == 200, resubmit.text
    assert resubmit.json()["status"] == "pending"
    assert resubmit.json()["version"] == 2
    assert client.post(f"/v1/certificates/{cert_id}/review",
                       json={"decision": "approved", "reason": "Corrected document verified"},
                       headers=admin).status_code == 200
    re_award = client.post(f"/v1/jobs/{second_id}/award", json={"bid_id": second_bid["bid_id"]},
                           headers=customer)
    assert re_award.status_code == 200, re_award.text


def test_notifications_really_delivered_to_fake_smtp_and_failures_reported(client, smtp_server, monkeypatch):
    actors = setup_actors(client)
    admin, customer, contractor = actors["admin"], actors["customer"], actors["contractor"]

    sent = client.post("/v1/admin/notifications",
                       json={"to_user_id": actors["contractor_id"], "channel": "email",
                             "subject": "Handy notification test",
                             "message": "This is a Handy delivery test to a stored user."},
                       headers=admin)
    assert sent.status_code == 200, sent.text
    body = sent.json()
    assert body["status"] == "sent"
    assert body["sent"] is True
    assert body["attempts"] == 1
    assert body["message_id"]
    assert body["error"] is None
    assert len(smtp_server.messages) == 1
    received = smtp_server.messages[0]
    assert "contractor@handy.ae" in received["data"]
    assert "Handy notification test" in received["data"]

    # A product event email is really delivered to the customer on receiving a bid.
    _approve_certificate(client, admin, contractor)
    job = client.post("/v1/jobs", json=job_payload(), headers=customer).json()
    bid = client.post(f"/v1/jobs/{job['job_id']}/bids",
                      json={"amount_aed": 450.0, "currency": "AED", "duration_days": 2},
                      headers=contractor)
    assert bid.status_code == 200, bid.text
    assert len(smtp_server.messages) == 2
    assert "customer@handy.ae" in smtp_server.messages[1]["data"]

    # Channel and recipient validation.
    assert client.post("/v1/admin/notifications",
                       json={"to_user_id": actors["contractor_id"], "channel": "sms",
                             "subject": "s", "message": "m"}, headers=admin).status_code == 422
    assert client.post("/v1/admin/notifications",
                       json={"to_user_id": "usr_does_not_exist", "channel": "email",
                             "subject": "s", "message": "m"}, headers=admin).status_code == 422
    assert client.post("/v1/admin/notifications",
                       json={"to_user_id": actors["contractor_id"], "channel": "email",
                             "subject": "s", "message": "m"}, headers=customer).status_code == 403

    # A send that fails is retried a bounded number of times and never reported sent.
    monkeypatch.setenv("SMTP_URL", "smtp://127.0.0.1:1")
    failed = client.post("/v1/admin/notifications",
                         json={"to_user_id": actors["contractor_id"], "channel": "email",
                               "subject": "Will fail", "message": "No server here."},
                         headers=admin)
    assert failed.status_code == 200, failed.text
    fail_body = failed.json()
    assert fail_body["status"] == "failed"
    assert fail_body["sent"] is False
    assert fail_body["attempts"] == 3
    assert fail_body["error"]

    # Missing setting is named, reported failed, and never sent.
    monkeypatch.delenv("SMTP_PASS")
    missing = client.post("/v1/admin/notifications",
                          json={"to_user_id": actors["contractor_id"], "channel": "email",
                                "subject": "Missing pass", "message": "Should name the setting."},
                          headers=admin)
    assert missing.status_code == 200
    miss_body = missing.json()
    assert miss_body["status"] == "failed"
    assert miss_body["sent"] is False
    assert "SMTP_PASS" in miss_body["error"]

    listed = client.get("/v1/admin/notifications", headers=admin)
    assert listed.status_code == 200
    attempts = listed.json()
    statuses = [a["status"] for a in attempts]
    assert "sent" in statuses and "failed" in statuses
    assert client.get("/v1/admin/notifications", headers=customer).status_code == 403


def test_get_filters_accept_query_or_json_body(client):
    actors = setup_actors(client)
    customer = actors["customer"]
    job = client.post("/v1/jobs", json=job_payload(), headers=customer).json()
    via_query = client.get("/v1/jobs?status=open&trade_category=plumbing", headers=customer)
    assert via_query.status_code == 200 and len(via_query.json()) == 1
    via_body = client.request("GET", "/v1/jobs", json={"status": "open", "trade_category": "plumbing"},
                              headers=customer)
    assert via_body.status_code == 200 and via_body.json()[0]["job_id"] == job["job_id"]
    export_body = client.request("GET", "/v1/exports", json={"kind": "jobs", "format": "csv"},
                                 headers=customer)
    assert export_body.status_code == 200 and export_body.json()["row_count"] == 1
    audit_body = client.request("GET", "/v1/audit", json={"action": "job.created"},
                                headers=actors["admin"])
    assert audit_body.status_code == 200
    assert any(e["action"] == "job.created" for e in audit_body.json())
