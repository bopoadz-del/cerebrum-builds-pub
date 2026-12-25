"""Rates, invoices (GST exact to the cent), PDF, credits, payments, refunds, balances and corrections."""

from __future__ import annotations

import base64
import io
import hashlib

import pymupdf

from conftest import make_machine, make_rate, propose_contract


def _returned_booking(api, token, machine_id, renter_id, site, out_at, in_at, out_meter, in_meter):
    b = api.post("/bookings", token, body={
        "machine_id": machine_id, "renter_id": renter_id, "site_name": site,
        "expected_return_at": in_at}).json()
    dep = api.post(f"/bookings/{b['id']}/depart", token, body={"checked_out_at": out_at, "checkout_hour_meter": out_meter})
    assert dep.status_code == 200, dep.text
    back = api.post(f"/bookings/{b['id']}/check-in", token, body={"checked_in_at": in_at, "checkin_hour_meter": in_meter})
    assert back.status_code == 200, back.text
    return back.json()


def test_rates_catalogue_unique_supersede_lookup_and_validation(app_client, owner, renter):
    make_rate(app_client, owner["token"], "excavator", effective_from="2024-01-01", hourly=120, daily=700, weekly=3500)
    # duplicate active class+date refused, old row not overwritten
    dup = app_client.post("/rates", owner["token"], body={
        "machine_class": "excavator", "hourly_rate": 130, "daily_rate": 750, "weekly_rate": 3700, "effective_from": "2024-01-01"})
    assert dup.status_code == 409 and dup.json().get("field") == "effective_from"
    # fixed class and money validation
    bad_class = app_client.post("/rates", owner["token"], body={
        "machine_class": "spaceship", "hourly_rate": 1, "daily_rate": 1, "weekly_rate": 1, "effective_from": "2024-01-01"})
    assert bad_class.status_code == 422 and bad_class.json().get("field") == "machine_class"
    too_precise = app_client.post("/rates", owner["token"], body={
        "machine_class": "bobcat", "hourly_rate": 10.123, "daily_rate": 1, "weekly_rate": 1, "effective_from": "2024-01-01"})
    assert too_precise.status_code == 422 and too_precise.json().get("field") == "hourly_rate"
    # another class and a later date allowed
    make_rate(app_client, owner["token"], "bobcat", effective_from="2024-01-01", hourly=80, daily=450, weekly=2000)
    later = make_rate(app_client, owner["token"], "excavator", effective_from="2024-06-01", hourly=135, daily=760, weekly=3800)

    # lookup: in force on or before the date; when none applies it answers plainly with no figure and names class and date
    missing = app_client.get("/rates/current?machine_class=excavator&as_of_date=2023-12-31", owner["token"])
    assert missing.status_code == 200, missing.text
    mbody = missing.json()
    assert mbody["missing"] is True and mbody["rate_id"] is None and mbody["hourly_rate"] is None
    assert mbody["daily_rate"] is None and mbody["weekly_rate"] is None and mbody["effective_from"] is None
    assert "excavator" in mbody["message"] and "2023-12-31" in mbody["message"]
    need = app_client.get("/rates/current?machine_class=excavator", owner["token"])
    assert need.status_code == 422 and need.json().get("field") == "as_of_date"
    jan = app_client.get("/rates/current?machine_class=excavator&as_of_date=2024-03-01", owner["token"]).json()
    assert jan["missing"] is False and jan["rate_id"]
    assert jan["hourly_rate"] == 120.0 and jan["daily_rate"] == 700.0 and jan["effective_from"] == "2024-01-01"
    jun = app_client.get("/rates/current?machine_class=excavator&as_of_date=2024-06-01", owner["token"]).json()
    assert jun["hourly_rate"] == 135.0 and jun["effective_from"] == "2024-06-01"

    # supersede the January row: old kept and marked, new correcting row used later; twice refused
    old_rows = app_client.get("/rates?machine_class=excavator", owner["token"]).json()["rates"]
    old_jan = next(r for r in old_rows if r["effective_from"] == "2024-01-01")
    sup = app_client.post(f"/rates/{old_jan['id']}/supersede", owner["token"], body={
        "hourly_rate": 125, "daily_rate": 720, "weekly_rate": 3600, "reason": "Fuel surcharge applied"})
    assert sup.status_code == 200, sup.text
    sbody = sup.json()
    assert sbody["supersedes_id"] == old_jan["id"] and sbody["hourly_rate"] == 125.0 and sbody["superseded_by"] is None
    again = app_client.post(f"/rates/{old_jan['id']}/supersede", owner["token"], body={
        "hourly_rate": 126, "daily_rate": 721, "weekly_rate": 3601, "reason": "Again"})
    assert again.status_code == 409
    after = app_client.get("/rates/current?machine_class=excavator&as_of_date=2024-03-01", owner["token"]).json()
    assert after["hourly_rate"] == 125.0 and after["rate_id"] == sbody["id"]
    all_rows = app_client.get("/rates?machine_class=excavator", owner["token"]).json()["rates"]
    marked = next(r for r in all_rows if r["id"] == old_jan["id"])
    assert marked["superseded_by"] == sbody["id"] and marked["hourly_rate"] == 120.0
    assert app_client.get("/rates", renter["token"]).status_code == 403
    assert app_client.get("/rates/current?machine_class=excavator&as_of_date=2024-03-01", renter["token"]).status_code == 403


def test_invoice_hourly_daily_weekly_gst_exact_and_proposed_contract_refusal(app_client, owner, renter, add_renter):
    machine = make_machine(app_client, owner["token"], "EX-05-100", "excavator", 5, 100)
    make_rate(app_client, owner["token"], "excavator", effective_from="2024-01-01", hourly=120.05, daily=700, weekly=3500)
    renter2 = add_renter("inv2@example.com", name="Rita", company_name="Rita Hire")

    # 1) hourly from the catalogue: 4h20m -> 4.33 h (half-up) x 120.05 = 519.8165 -> 519.82; GST 51.982 -> 51.98; total 571.80
    b1 = _returned_booking(app_client, owner["token"], machine["id"], renter["id"], "Hourly Site",
                           "2024-01-10T08:00:00+11:00", "2024-01-10T12:20:00+11:00", 100, 120)
    assert b1["rental_hours"] == 4.33
    inv1 = app_client.post("/invoices", owner["token"], body={
        "invoice_number": "INV-H-001", "issue_date": "2024-01-11", "booking_id": b1["id"]})
    assert inv1.status_code == 200, inv1.text
    i1 = inv1.json()
    assert i1["rate_basis"] == "hourly" and i1["rate_source"] == "catalogue"
    assert i1["line_quantity"] == 4.33 and i1["line_unit_rate"] == 120.05
    assert i1["hire_subtotal"] == 519.82 and i1["gst_amount"] == 51.98 and i1["total_amount"] == 571.80
    assert i1["balance"] == 571.80 and i1["status"] == "issued"
    # duplicate invoice number refused by field; same pressed twice is a conflict with the invoice state
    dup = app_client.post("/invoices", owner["token"], body={
        "invoice_number": "INV-H-001", "issue_date": "2024-01-12", "booking_id": b1["id"]})
    assert dup.status_code == 422 and dup.json().get("field") == "invoice_number"
    again = app_client.post("/invoices", owner["token"], body={
        "invoice_number": "INV-H-001", "issue_date": "2024-01-11", "booking_id": b1["id"]})
    assert again.status_code == 409 and again.json()["current_state"]["id"] == i1["id"]
    assert app_client.get("/invoices", owner["token"]).json()["count"] == 1

    # 2) daily from an accepted contract snapshot: 49 hours -> ceil(49/24)=3 days x 700 = 2100; GST 210; total 2310
    contract_d = propose_contract(app_client, owner["token"], renter["id"], machine["id"], "C-INV-DAILY",
                                  rate_basis="daily", hire_start="2024-04-01", hire_end="2024-04-10")
    assert app_client.post(f"/contracts/{contract_d['id']}/accept", renter["token"], body={"seen_version": 1}).status_code == 200
    bd = _returned_booking(app_client, owner["token"], machine["id"], renter["id"], "Daily Site",
                           "2024-04-02T08:00:00+11:00", "2024-04-04T09:00:00+11:00", 120, 160)
    assert bd["rental_hours"] == 49.0
    invd = app_client.post("/invoices", owner["token"], body={"invoice_number": "INV-D-001", "issue_date": "2024-04-05", "booking_id": bd["id"]})
    assert invd.status_code == 200, invd.text
    idd = invd.json()
    assert idd["rate_basis"] == "daily" and idd["rate_source"] == "contract_snapshot"
    assert idd["line_quantity"] == 3.0 and idd["line_unit_rate"] == 700.0
    assert idd["hire_subtotal"] == 2100.0 and idd["gst_amount"] == 210.0 and idd["total_amount"] == 2310.0

    # 3) weekly from an accepted contract snapshot: 385 hours -> ceil(385/168)=3 weeks x 3500 = 10500; GST 1050
    contract_w = propose_contract(app_client, owner["token"], renter["id"], machine["id"], "C-INV-WEEKLY",
                                  rate_basis="weekly", hire_start="2024-05-01", hire_end="2024-05-30")
    assert app_client.post(f"/contracts/{contract_w['id']}/accept", renter["token"], body={"seen_version": 1}).status_code == 200
    bw = _returned_booking(app_client, owner["token"], machine["id"], renter["id"], "Weekly Site",
                           "2024-05-02T08:00:00+11:00", "2024-05-18T09:00:00+11:00", 160, 500)
    assert bw["rental_hours"] == 385.0
    invw = app_client.post("/invoices", owner["token"], body={"invoice_number": "INV-W-001", "issue_date": "2024-05-19", "booking_id": bw["id"]})
    assert invw.status_code == 200, invw.text
    iw = invw.json()
    assert iw["rate_basis"] == "weekly" and iw["line_quantity"] == 3.0 and iw["line_unit_rate"] == 3500.0
    assert iw["hire_subtotal"] == 10500.0 and iw["gst_amount"] == 1050.0 and iw["total_amount"] == 11550.0
    # get one invoice and list status filters; renter sees own only, another renter 404
    assert app_client.get(f"/invoices/{i1['id']}", renter["token"]).status_code == 200
    assert app_client.get(f"/invoices/{i1['id']}", renter2["token"]).status_code == 404
    assert app_client.get("/invoices", renter["token"]).json()["count"] == 3
    assert app_client.get("/invoices", renter2["token"]).json()["count"] == 0
    assert app_client.get("/invoices?status=issued", owner["token"]).json()["count"] == 3
    assert app_client.get("/invoices?status=bogus", owner["token"]).status_code == 422

    # 4) invoice refused while only a proposed contract covers the departure date
    bo = _returned_booking(app_client, owner["token"], machine["id"], renter2["id"], "Proposed Site",
                           "2024-07-02T08:00:00+11:00", "2024-07-02T18:00:00+11:00", 500, 510)
    prop = propose_contract(app_client, owner["token"], renter2["id"], machine["id"], "C-INV-PROP",
                            rate_basis="daily", hire_start="2024-07-01", hire_end="2024-07-05")
    refused = app_client.post("/invoices", owner["token"], body={
        "invoice_number": "INV-P-001", "issue_date": "2024-07-03", "booking_id": bo["id"]})
    assert refused.status_code == 409 and "C-INV-PROP" in refused.text and "accept" in refused.text.lower()
    # the renter accepts; now the same invoice is priced from the accepted contract snapshot
    assert app_client.post(f"/contracts/{prop['id']}/accept", renter2["token"], body={"seen_version": 1}).status_code == 200
    ok = app_client.post("/invoices", owner["token"], body={"invoice_number": "INV-P-001", "issue_date": "2024-07-03", "booking_id": bo["id"]})
    assert ok.status_code == 200, ok.text
    assert ok.json()["rate_source"] == "contract_snapshot" and ok.json()["rate_basis"] == "daily"

    # 5) no catalogue rate in force for the class -> pricing refused naming class and date
    bob = make_machine(app_client, owner["token"], "BOB-500", "bobcat", 2, 10)
    bb = _returned_booking(app_client, owner["token"], bob["id"], renter["id"], "Bobcat Site",
                           "2024-08-01T08:00:00+11:00", "2024-08-01T12:00:00+11:00", 10, 14)
    norate = app_client.post("/invoices", owner["token"], body={"invoice_number": "INV-BOB-1", "issue_date": "2024-08-02", "booking_id": bb["id"]})
    assert norate.status_code == 409 and "bobcat" in norate.text and "2024-08-01" in norate.text
    # an invoice can only be raised from a returned booking (not while scheduled or on hire)
    sched = app_client.post("/bookings", owner["token"], body={
        "machine_id": machine["id"], "renter_id": renter["id"], "site_name": "Not Returned",
        "expected_return_at": "2024-09-02T08:00:00+11:00"}).json()
    not_returned = app_client.post("/invoices", owner["token"], body={
        "invoice_number": "INV-NR-1", "issue_date": "2024-09-01", "booking_id": sched["id"]})
    assert not_returned.status_code == 409


def test_invoice_pdf_cancel_credit_refund_and_balance_flow(app_client, owner, renter):
    machine = make_machine(app_client, owner["token"], "EX-05-110", "excavator", 5, 100)
    make_rate(app_client, owner["token"], "excavator", hourly=120, daily=700, weekly=3500)
    b = _returned_booking(app_client, owner["token"], machine["id"], renter["id"], "PDF Site",
                          "2024-01-25T07:30:00+11:00", "2024-02-01T16:30:00+11:00", 100, 200)
    inv = app_client.post("/invoices", owner["token"], body={
        "invoice_number": "INV-PDF-001", "issue_date": "2024-02-05", "booking_id": b["id"]}).json()
    # 177 h x 120 = 21240; GST 2124; total 23364
    assert inv["hire_subtotal"] == 21240.0 and inv["gst_amount"] == 2124.0 and inv["total_amount"] == 23364.0

    # PDF is whole and readable, with GST line, amounts and the recorded-not-moved notice
    pdf = app_client.get(f"/invoices/{inv['id']}/pdf", renter["token"])
    assert pdf.status_code == 200, pdf.text
    p = pdf.json()
    assert p["file_name"].endswith(".pdf") and p["mime_type"] == "application/pdf" and p["size"] > 0
    raw = base64.b64decode(p["content_base64"])
    assert hashlib.sha256(raw).hexdigest() == p["sha256"] and len(raw) == p["size"]
    doc = pymupdf.open(stream=raw, filetype="pdf")
    text = "\n".join(page.get_text() for page in doc)
    assert "INV-PDF-001" in text
    assert "GST" in text and "2124.00" in text
    assert "23364.00" in text and "21240.00" in text
    assert "Payment is only recorded by Fleet101" in text and "No money is moved by this product" in text
    # country and currency from the deploy settings are shown on the PDF
    assert "Currency: AUD" in text and "Country: AU" in text
    # this invoice has no accepted contract, so neither side's e-mail, phone or address is shown
    for secret in ("owner@fleet101.example", "renter@example.com", "+61290000000", "1 George St"):
        assert secret not in text, secret
    assert "CANCELLED" not in text

    # credit note: validates, caps at total less existing credits, GST on its own line
    bad_credit = app_client.post(f"/invoices/{inv['id']}/credit", owner["token"], body={
        "credit_number": "CN-001", "credit_subtotal": 999999, "reason": "Too much"})
    assert bad_credit.status_code == 409
    credit = app_client.post(f"/invoices/{inv['id']}/credit", owner["token"], body={
        "credit_number": "CN-001", "credit_subtotal": 500, "reason": "Damaged machine discount"})
    assert credit.status_code == 200, credit.text
    cbody = credit.json()
    assert cbody["subtotal"] == 500.0 and cbody["gst_amount"] == 50.0 and cbody["total_amount"] == 550.0
    # same press twice is a conflict; duplicate credit number by field
    again = app_client.post(f"/invoices/{inv['id']}/credit", owner["token"], body={
        "credit_number": "CN-001", "credit_subtotal": 500, "reason": "Damaged machine discount"})
    assert again.status_code == 409
    dup_num = app_client.post(f"/invoices/{inv['id']}/credit", owner["token"], body={
        "credit_number": "CN-001", "credit_subtotal": 10, "reason": "Other"})
    assert dup_num.status_code == 422 and dup_num.json().get("field") == "credit_number"
    # balance after credit
    bal = app_client.get(f"/invoices/{inv['id']}/balance", owner["token"]).json()
    assert bal["credits_total"] == 550.0 and bal["balance"] == 23364.0 - 550.0

    # payments: refused above outstanding balance; double press counts once; reference unique per invoice
    over = app_client.post(f"/invoices/{inv['id']}/payments", owner["token"], body={
        "payment_date": "2024-02-10", "amount": 999999, "method": "bank_transfer", "reference": "TX-OVER"})
    assert over.status_code == 409 and "exceeds" in over.text.lower()
    pay_body = {"payment_date": "2024-02-10", "amount": 2000.0, "method": "bank_transfer", "reference": "TX-001"}
    pay = app_client.post(f"/invoices/{inv['id']}/payments", owner["token"], body=pay_body)
    assert pay.status_code == 200, pay.text
    pbody = pay.json()
    assert pbody["amount_paid"] == 2000.0 and pbody["balance"] == 23364.0 - 550.0 - 2000.0
    assert "no money is moved" in pbody["note"].lower()
    pay_again = app_client.post(f"/invoices/{inv['id']}/payments", owner["token"], body=pay_body)
    assert pay_again.status_code == 409 and pay_again.json()["current_state"]["balance"] == pbody["balance"]
    dup_ref = app_client.post(f"/invoices/{inv['id']}/payments", owner["token"], body={**pay_body, "amount": 10.0})
    assert dup_ref.status_code == 422 and dup_ref.json().get("field") == "reference"
    # insufficient method fixed set
    bad_method = app_client.post(f"/invoices/{inv['id']}/payments", owner["token"], body={
        "payment_date": "2024-02-11", "amount": 1.0, "method": "bitcoin", "reference": "TX-BAD"})
    assert bad_method.status_code == 422 and bad_method.json().get("field") == "method"

    # refund against the credit note: never above the credit's remaining or net payments
    too_big = app_client.post(f"/invoices/{inv['id']}/refunds", owner["token"], body={
        "refund_date": "2024-03-05", "amount": 600.0, "method": "bank_transfer", "reference": "RF-BIG",
        "credit_note_id": cbody["id"]})
    assert too_big.status_code == 409
    wrong_credit = app_client.post(f"/invoices/{inv['id']}/refunds", owner["token"], body={
        "refund_date": "2024-03-05", "amount": 10.0, "method": "bank_transfer", "reference": "RF-BAD",
        "credit_note_id": 99999})
    assert wrong_credit.status_code == 404
    refund = app_client.post(f"/invoices/{inv['id']}/refunds", owner["token"], body={
        "refund_date": "2024-03-05", "amount": 550.0, "method": "bank_transfer", "reference": "RF-001",
        "credit_note_id": cbody["id"]})
    assert refund.status_code == 200, refund.text
    # balance = total - (paid - refunded) - credits = 23364 - (2000-550) - 550 = 21364
    assert refund.json()["balance"] == 21364.0
    bal2 = app_client.get(f"/invoices/{inv['id']}/balance", renter["token"]).json()
    assert bal2["amount_paid"] == 1450.0 and bal2["credits_total"] == 550.0 and bal2["balance"] == 21364.0
    # payments list holds payment and refund, scoped to owner/renter own, other renter 404 would apply
    listed = app_client.get(f"/invoices/{inv['id']}/payments", renter["token"]).json()
    assert listed["count"] == 2 and {x["kind"] for x in listed["payments"]} == {"payment", "refund"}
    # refund above net payments refused (credit has room after the refund, but payments do not)
    over_refund = app_client.post(f"/invoices/{inv['id']}/refunds", owner["token"], body={
        "refund_date": "2024-03-06", "amount": 2000.0, "method": "bank_transfer", "reference": "RF-OVER",
        "credit_note_id": cbody["id"]})
    assert over_refund.status_code == 409

    # a separate invoice cancels with a linked credit; PDF is marked CANCELLED and shows the credit note
    b2 = _returned_booking(app_client, owner["token"], machine["id"], renter["id"], "Cancel Site",
                           "2024-03-10T08:00:00+11:00", "2024-03-11T08:00:00+11:00", 200, 300)
    inv2 = app_client.post("/invoices", owner["token"], body={
        "invoice_number": "INV-CAN-001", "issue_date": "2024-03-12", "booking_id": b2["id"]}).json()
    assert inv2["total_amount"] == 3168.0
    cancelled = app_client.post(f"/invoices/{inv2['id']}/cancel", owner["token"], body={"reason": "Hire cancelled"})
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "cancelled" and cancelled.json()["credit_note_id"]
    assert app_client.post(f"/invoices/{inv2['id']}/cancel", owner["token"], body={"reason": "Hire cancelled"}).status_code == 409
    pdf2 = app_client.get(f"/invoices/{inv2['id']}/pdf", owner["token"]).json()
    doc2 = pymupdf.open(stream=base64.b64decode(pdf2["content_base64"]), filetype="pdf")
    text2 = "\n".join(page.get_text() for page in doc2)
    assert "CANCELLED" in text2 and "INV-CAN-001" in text2 and "Credit" in text2
    # the cancelled invoice stops counting in totals and list filter sees it
    assert app_client.get("/invoices?status=cancelled", owner["token"]).json()["count"] == 1
    assert any(i["id"] == inv2["id"] and i["status"] == "cancelled" for i in app_client.get("/invoices", owner["token"]).json()["invoices"])

    # P5 partly-paid dead end: cancel refused while net payments exist; follow credit -> refund -> cancel order
    b3 = _returned_booking(app_client, owner["token"], machine["id"], renter["id"], "Partly Site",
                           "2024-04-10T08:00:00+11:00", "2024-04-10T12:20:00+11:00", 300, 310)
    inv3 = app_client.post("/invoices", owner["token"], body={
        "invoice_number": "INV-PART-001", "issue_date": "2024-04-11", "booking_id": b3["id"]}).json()
    total3 = inv3["total_amount"]  # 4.33 h x 120 = 519.60; GST 51.96; total 571.56
    assert total3 == 571.56
    assert app_client.post(f"/invoices/{inv3['id']}/payments", owner["token"], body={
        "payment_date": "2024-04-12", "amount": 100.0, "method": "cash", "reference": "PART-001"}).status_code == 200
    refused_cancel = app_client.post(f"/invoices/{inv3['id']}/cancel", owner["token"], body={"reason": "Cancel now"})
    assert refused_cancel.status_code == 409 and "refund" in refused_cancel.text.lower()
    # credit the unpaid remainder (571.56 - 100 = 471.56 total; subtotal 428.69 + GST 42.87)
    rem_credit = app_client.post(f"/invoices/{inv3['id']}/credit", owner["token"], body={
        "credit_number": "CN-PART-001", "credit_subtotal": 428.69, "reason": "Unpaid remainder credited"})
    assert rem_credit.status_code == 200, rem_credit.text
    rem_credit = rem_credit.json()
    assert rem_credit["total_amount"] == 471.56
    # refund the recorded 100 against that credit, then cancel
    ref3 = app_client.post(f"/invoices/{inv3['id']}/refunds", owner["token"], body={
        "refund_date": "2024-04-13", "amount": 100.0, "method": "cash", "reference": "PART-RF-1",
        "credit_note_id": rem_credit["id"]})
    assert ref3.status_code == 200, ref3.text
    can3 = app_client.post(f"/invoices/{inv3['id']}/cancel", owner["token"], body={"reason": "Partly paid, now refunded"})
    assert can3.status_code == 200, can3.text
    # credits now add to the full total: 471.56 + remaining 100.00
    bal3 = app_client.get(f"/invoices/{inv3['id']}/balance", owner["token"]).json()
    assert bal3["status"] == "cancelled" and bal3["amount_paid"] == 0.0
    assert bal3["credits_total"] == 571.56 and bal3["balance"] == 0.0


def test_payment_part_payment_exactness_and_corrections(app_client, owner, renter):
    machine = make_machine(app_client, owner["token"], "EX-08-120", "excavator", 8, 100)
    make_rate(app_client, owner["token"], "excavator", hourly=120, daily=700, weekly=3500)
    # 24.00 h -> 2880 + 288 = 3168.00
    b = _returned_booking(app_client, owner["token"], machine["id"], renter["id"], "Pay Site",
                          "2024-01-01T08:00:00+11:00", "2024-01-02T08:00:00+11:00", 100, 140)
    inv = app_client.post("/invoices", owner["token"], body={
        "invoice_number": "INV-PAY-001", "issue_date": "2024-01-03", "booking_id": b["id"]}).json()
    assert inv["total_amount"] == 3168.0

    # part payments are allocated to the cent; the last part is the balance, one cent more refused
    for d, amt, ref in (("2024-01-05", 1000.01, "P-1"), ("2024-01-06", 1000.01, "P-2")):
        r = app_client.post(f"/invoices/{inv['id']}/payments", owner["token"], body={
            "payment_date": d, "amount": amt, "method": "cash", "reference": ref})
        assert r.status_code == 200, r.text
    mid = app_client.get(f"/invoices/{inv['id']}/balance", owner["token"]).json()
    assert mid["amount_paid"] == 2000.02 and mid["balance"] == 1167.98
    one_cent_over = app_client.post(f"/invoices/{inv['id']}/payments", owner["token"], body={
        "payment_date": "2024-01-07", "amount": 1167.99, "method": "cash", "reference": "P-OVER"})
    assert one_cent_over.status_code == 409
    last = app_client.post(f"/invoices/{inv['id']}/payments", owner["token"], body={
        "payment_date": "2024-01-07", "amount": 1167.98, "method": "bank_transfer", "reference": "P-3"})
    assert last.status_code == 200, last.text
    assert last.json()["balance"] == 0.0 and last.json()["amount_paid"] == 3168.0
    assert app_client.get(f"/invoices/{inv['id']}", owner["token"]).json()["status"] == "paid"
    assert app_client.post(f"/invoices/{inv['id']}/payments", owner["token"], body={
        "payment_date": "2024-01-08", "amount": 0.01, "method": "cash", "reference": "P-4"}).status_code == 409

    # payment correction: reason required, same value refused, reference duplicate refused, recompute balance
    payments = app_client.get(f"/invoices/{inv['id']}/payments", owner["token"]).json()["payments"]
    p1 = next(p for p in payments if p["reference"] == "P-1")
    no_reason = app_client.post(f"/payments/{p1['id']}/corrections", owner["token"], body={"field_name": "amount", "new_value": "900"})
    assert no_reason.status_code == 422 and no_reason.json().get("field") == "reason"
    same = app_client.post(f"/payments/{p1['id']}/corrections", owner["token"], body={
        "field_name": "amount", "new_value": "1000.01", "reason": "Same"})
    assert same.status_code == 422 and same.json().get("field") == "new_value"
    dup_ref = app_client.post(f"/payments/{p1['id']}/corrections", owner["token"], body={
        "field_name": "reference", "new_value": "P-2", "reason": "Dup"})
    assert dup_ref.status_code == 422 and dup_ref.json().get("field") == "new_value"
    # reducing a payment on a fully paid invoice reopens the balance
    corrected = app_client.post(f"/payments/{p1['id']}/corrections", owner["token"], body={
        "field_name": "amount", "new_value": "500.01", "reason": "Recorded twice, part reversed"})
    assert corrected.status_code == 200, corrected.text
    cbody = corrected.json()
    assert cbody["old_value"] == "1000.01" and cbody["new_value"] == "500.01"
    assert cbody["amount_paid"] == 2668.0 and cbody["balance"] == 500.0
    inv_now = app_client.get(f"/invoices/{inv['id']}", owner["token"]).json()
    assert inv_now["status"] == "partially_paid" and inv_now["balance"] == 500.0
    # a correction that would make net payments exceed the invoice total is refused
    too_high = app_client.post(f"/payments/{p1['id']}/corrections", owner["token"], body={
        "field_name": "amount", "new_value": "1500.00", "reason": "Too high"})
    assert too_high.status_code == 409
    # correcting another field keeps old value and history
    date_fix = app_client.post(f"/payments/{p1['id']}/corrections", owner["token"], body={
        "field_name": "payment_date", "new_value": "2024-01-04", "reason": "Wrong date"})
    assert date_fix.status_code == 200 and date_fix.json()["old_value"] == "2024-01-05" and date_fix.json()["new_value"] == "2024-01-04"
    # renter cannot correct a payment or record one
    assert app_client.post(f"/payments/{p1['id']}/corrections", renter["token"], body={
        "field_name": "amount", "new_value": "10", "reason": "x"}).status_code == 403
    assert app_client.post(f"/invoices/{inv['id']}/payments", renter["token"], body={
        "payment_date": "2024-01-09", "amount": 1, "method": "cash", "reference": "RX"}).status_code == 403


def test_invoice_pdf_opens_other_side_contacts_only_once_contract_accepted(app_client, owner, renter):
    profile = app_client.put("/business-profile", owner["token"], body={
        "company_name": "Harbour Hire Pty Ltd", "abn": "51824753556",
        "address": "77 Harbour Rd, Sydney NSW 2000", "email": "accounts@harbourhire.example",
        "phone": "+61290002222"})
    assert profile.status_code == 200, profile.text
    # change the held renter details to distinctive values
    assert app_client.patch("/renters/" + renter["id"], owner["token"], body={
        "name": "Rita", "company_name": "Rita Earthworks", "phone": "+61290003333",
        "address": "42 Quarry Rd, Parramatta NSW 2150"}).status_code == 200
    machine = make_machine(app_client, owner["token"], "EX-08-PDFC", "excavator", 8, 100)
    make_rate(app_client, owner["token"], "excavator", hourly=120, daily=700, weekly=3500)
    contract = propose_contract(app_client, owner["token"], renter["id"], machine["id"], "C-PDFC-001",
                                hire_start="2024-05-01", hire_end="2024-05-10")
    assert app_client.post(f"/contracts/{contract['id']}/accept", renter["token"], body={"seen_version": 1}).status_code == 200
    booking = _returned_booking(app_client, owner["token"], machine["id"], renter["id"], "Accepted Site",
                                "2024-05-02T08:00:00+10:00", "2024-05-03T08:00:00+10:00", 100, 124)
    inv = app_client.post("/invoices", owner["token"], body={
        "invoice_number": "INV-PDFC-001", "issue_date": "2024-05-04", "booking_id": booking["id"]}).json()
    assert inv["rate_source"] == "contract_snapshot"
    pdf = app_client.get(f"/invoices/{inv['id']}/pdf", renter["token"])
    assert pdf.status_code == 200, pdf.text
    doc = pymupdf.open(stream=base64.b64decode(pdf.json()["content_base64"]), filetype="pdf")
    text = "\n".join(page.get_text() for page in doc)
    for shown in ("Harbour Hire Pty Ltd", "77 Harbour Rd, Sydney NSW 2000", "accounts@harbourhire.example",
                  "+61290002222", "Rita Earthworks", "42 Quarry Rd, Parramatta NSW 2150", "+61290003333"):
        assert shown in text, shown


def test_formula_executor_block_produces_line_credit_and_part_payment_figures(app_client, owner, renter, monkeypatch):
    """B8: invoice line totals, GST, credit notes and part payments are computed by formula_executor."""
    from factory_stamped import store_blocks

    calls: list[dict] = []
    real_run = store_blocks.run

    def spy(block_id, /, **kwargs):
        if block_id == "formula_executor":
            calls.append(dict(kwargs))
        return real_run(block_id, **kwargs)

    monkeypatch.setattr(store_blocks, "run", spy)
    machine = make_machine(app_client, owner["token"], "EX-FM-001", "excavator", 5, 100)
    make_rate(app_client, owner["token"], "excavator", effective_from="2024-01-01", hourly=120.05, daily=700, weekly=3500)
    booking = _returned_booking(app_client, owner["token"], machine["id"], renter["id"], "Formula Site",
                                "2024-01-10T08:00:00+11:00", "2024-01-10T12:20:00+11:00", 100, 120)
    invoice = app_client.post("/invoices", owner["token"], body={
        "invoice_number": "INV-F-001", "issue_date": "2024-01-11", "booking_id": booking["id"]})
    assert invoice.status_code == 200, invoice.text
    body = invoice.json()
    assert body["hire_subtotal"] == 519.82 and body["gst_amount"] == 51.98 and body["total_amount"] == 571.80

    credit = app_client.post(f"/invoices/{body['id']}/credit", owner["token"], body={
        "credit_number": "CN-F-001", "credit_subtotal": 100.0, "reason": "Formula credit"})
    assert credit.status_code == 200, credit.text
    assert credit.json()["gst_amount"] == 10.0 and credit.json()["total_amount"] == 110.0

    payment = app_client.post(f"/invoices/{body['id']}/payments", owner["token"], body={
        "payment_date": "2024-01-12", "amount": 100.01, "method": "cash", "reference": "PAY-F-1"})
    assert payment.status_code == 200, payment.text

    keys = [c.get("formula_key") for c in calls]
    assert "unit_cost_total" in keys and "cost_plus_additions" in keys and "interim_payment" in keys
    assert all(isinstance(c.get("input_values"), dict) for c in calls)


def test_document_writer_block_produces_the_readable_invoice_pdf(app_client, owner, renter, monkeypatch):
    """B9: the invoice PDF is written by document_writer with the hire line, GST apart and recorded-not-moved notice."""
    import json

    from factory_stamped import store_blocks

    captured: list[dict] = []
    real_run = store_blocks.run

    def spy(block_id, /, **kwargs):
        if block_id == "document_writer":
            captured.append(dict(kwargs))
        return real_run(block_id, **kwargs)

    monkeypatch.setattr(store_blocks, "run", spy)
    machine = make_machine(app_client, owner["token"], "EX-DW-001", "excavator", 5, 100)
    make_rate(app_client, owner["token"], "excavator", hourly=120, daily=700, weekly=3500)
    booking = _returned_booking(app_client, owner["token"], machine["id"], renter["id"], "Document Site",
                                "2024-02-01T08:00:00+11:00", "2024-02-01T16:00:00+11:00", 100, 110)
    invoice = app_client.post("/invoices", owner["token"], body={
        "invoice_number": "INV-DW-001", "issue_date": "2024-02-02", "booking_id": booking["id"]})
    assert invoice.status_code == 200, invoice.text
    pdf = app_client.get(f"/invoices/{invoice.json()['id']}/pdf", owner["token"])
    assert pdf.status_code == 200, pdf.text
    payload = pdf.json()
    raw = base64.b64decode(payload["content_base64"])
    assert raw.startswith(b"%PDF") and len(raw) > 1000

    assert captured, "document_writer was not called"
    form = captured[-1].get("input") or {}
    assert form.get("format") == "pdf" and str(form.get("title", "")).startswith("Tax Invoice")
    form_text = json.dumps(form)
    assert "GST" in form_text and "Payment is only recorded" in form_text

    document = pymupdf.open(stream=raw, filetype="pdf")
    text = "\n".join(page.get_text() for page in document)
    assert "Tax Invoice INV-DW-001" in text
    assert "GST" in text and "Payment is only recorded by Fleet101" in text
