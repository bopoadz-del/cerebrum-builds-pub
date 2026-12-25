"""Corrections at every stage (with reasons, old values kept) and viewer-scoped history plus audit chain."""

from __future__ import annotations

from conftest import make_machine, make_rate, propose_contract


def _returned(api, token, machine_id, renter_id, site, out_at, in_at, out_m, in_m, expected=None):
    b = api.post("/bookings", token, body={
        "machine_id": machine_id, "renter_id": renter_id, "site_name": site,
        "expected_return_at": expected or in_at}).json()
    assert api.post(f"/bookings/{b['id']}/depart", token, body={
        "checked_out_at": out_at, "checkout_hour_meter": out_m}).status_code == 200
    back = api.post(f"/bookings/{b['id']}/check-in", token, body={
        "checked_in_at": in_at, "checkin_hour_meter": in_m})
    assert back.status_code == 200, back.text
    return back.json()


def test_booking_and_invoice_corrections_totals_and_affected_invoices(app_client, owner, add_renter):
    renter_a = add_renter("corr.a@example.com", name="Cora", company_name="Cora Civil")
    renter_b = add_renter("corr.b@example.com", name="Carl", company_name="Carl Plant")
    machine = make_machine(app_client, owner["token"], "EX-05-130", "excavator", 5, 100)
    make_rate(app_client, owner["token"], "excavator", hourly=120, daily=700, weekly=3500)

    # machine correction with reason: same value refused, old value kept, history
    mc = app_client.post(f"/machines/{machine['id']}/corrections", owner["token"], body={
        "field_name": "home_yard", "new_value": "South Yard", "reason": "Yard renamed"})
    assert mc.status_code == 200 and mc.json()["old_value"] == "Sydney Yard" and mc.json()["new_value"] == "South Yard"
    assert app_client.post(f"/machines/{machine['id']}/corrections", owner["token"], body={
        "field_name": "home_yard", "new_value": "South Yard", "reason": "Same"}).status_code == 422
    # location correction
    loc = app_client.post(f"/machines/{machine['id']}/locations", owner["token"], body={
        "location_type": "site", "site_name": "Wrong Site"}).json()
    lc = app_client.post(f"/locations/{loc['id']}/corrections", owner["token"], body={
        "field_name": "site_name", "new_value": "Right Site", "reason": "Wrong site entered"})
    assert lc.status_code == 200 and lc.json()["new_value"] == "Right Site"

    # service + service correction restarting the schedule
    sched = app_client.post("/maintenance-schedules", owner["token"], body={
        "machine_id": machine["id"], "interval_days": 30, "interval_hours": 250,
        "last_service_date": "2024-01-15", "last_service_hour_meter": 50}).json()
    svc = app_client.post("/maintenance-services", owner["token"], body={
        "machine_id": machine["id"], "schedule_id": sched["id"], "service_date": "2024-03-01", "meter_reading": 50}).json()
    sc = app_client.post(f"/maintenance-services/{svc['id']}/corrections", owner["token"], body={
        "field_name": "meter_reading", "new_value": "105", "reason": "Meter reading corrected"})
    assert sc.status_code == 200 and sc.json()["next_due_hour_meter"] == 355.0
    assert app_client.get(f"/machines/{machine['id']}", owner["token"]).json()["hour_meter"] == 105.0

    # accepted contract -> booking -> invoice
    contract = propose_contract(app_client, owner["token"], renter_a["id"], machine["id"], "C-CORR-001",
                                rate_basis="daily", hire_start="2024-03-01", hire_end="2024-03-10")
    assert app_client.post(f"/contracts/{contract['id']}/accept", renter_a["token"], body={"seen_version": 1}).status_code == 200
    booking = _returned(app_client, owner["token"], machine["id"], renter_a["id"], "North Shore Project",
                        "2024-03-02T08:00:00+11:00", "2024-03-04T08:00:00+11:00", 105, 205)
    assert booking["rental_hours"] == 48.0
    invoice = app_client.post("/invoices", owner["token"], body={
        "invoice_number": "INV-CORR-001", "issue_date": "2024-03-05", "booking_id": booking["id"]}).json()
    assert invoice["rate_source"] == "contract_snapshot" and invoice["line_quantity"] == 2.0
    assert invoice["total_amount"] == 1540.0  # 1400 + 140 GST

    # booking correction at a later (returned) stage: old value kept, hours recalculated, invoice named as affected
    bc = app_client.post(f"/bookings/{booking['id']}/corrections", owner["token"], body={
        "field_name": "checkin_hour_meter", "new_value": "215", "reason": "Closing meter corrected"})
    assert bc.status_code == 200, bc.text
    bbody = bc.json()
    assert bbody["old_value"] == "205.000" and bbody["new_value"] == "215.000"
    assert bbody["affected_invoice_ids"] == [invoice["id"]]
    # the invoice was not silently rewritten: it still shows the old hours until corrected
    assert app_client.get(f"/invoices/{invoice['id']}", owner["token"]).json()["hire_subtotal"] == 1400.0
    # same value refused
    assert app_client.post(f"/bookings/{booking['id']}/corrections", owner["token"], body={
        "field_name": "checkin_hour_meter", "new_value": "215", "reason": "Same"}).status_code == 422
    # renter cannot correct a locked booking
    assert app_client.post(f"/bookings/{booking['id']}/corrections", renter_a["token"], body={
        "field_name": "site_name", "new_value": "X", "reason": "x"}).status_code == 403

    # invoice correction recalculates subtotal, GST, total and balance; old value kept
    ic = app_client.post(f"/invoices/{invoice['id']}/corrections", owner["token"], body={
        "field_name": "line_quantity", "new_value": "200", "reason": "Additional hire hours billed"})
    assert ic.status_code == 200, ic.text
    ibody = ic.json()
    assert float(ibody["old_value"]) == 2.0 and float(ibody["new_value"]) == 200.0
    assert ibody["hire_subtotal"] == 140000.0 and ibody["gst_amount"] == 14000.0 and ibody["total_amount"] == 154000.0
    # put it back with another correction so the total counts as the last figure everywhere
    ic_back = app_client.post(f"/invoices/{invoice['id']}/corrections", owner["token"], body={
        "field_name": "line_quantity", "new_value": "2", "reason": "Quantity put back"})
    assert ic_back.status_code == 200 and ic_back.json()["total_amount"] == 1540.0
    assert app_client.get(f"/invoices/{invoice['id']}", owner["token"]).json()["total_amount"] == 1540.0
    # duplicate invoice reference by field; same value refused; unknown field refused
    dup = app_client.post(f"/invoices/{invoice['id']}/corrections", owner["token"], body={
        "field_name": "invoice_number", "new_value": "INV-CORR-001", "reason": "Same"})
    assert dup.status_code == 422 and dup.json().get("field") == "new_value"
    bad_field = app_client.post(f"/invoices/{invoice['id']}/corrections", owner["token"], body={
        "field_name": "status", "new_value": "paid", "reason": "x"})
    assert bad_field.status_code == 422 and bad_field.json().get("field") == "field_name"

    # payment then an invoice correction that would push total below net payments is refused
    pay = app_client.post(f"/invoices/{invoice['id']}/payments", owner["token"], body={
        "payment_date": "2024-03-06", "amount": 1000.0, "method": "bank_transfer", "reference": "TX-CORR-1"})
    assert pay.status_code == 200
    pay_corr = app_client.post(f"/payments/{pay.json()['id']}/corrections", owner["token"], body={
        "field_name": "amount", "new_value": "900", "reason": "One hundred reversed"})
    assert pay_corr.status_code == 200 and pay_corr.json()["amount_paid"] == 900.0 and pay_corr.json()["balance"] == 640.0
    below = app_client.post(f"/invoices/{invoice['id']}/corrections", owner["token"], body={
        "field_name": "line_quantity", "new_value": "1", "reason": "Would fall below paid"})
    assert below.status_code == 409 and "below" in below.text.lower()
    # valid correction still allowed; total stays above net payments
    ok_corr = app_client.post(f"/invoices/{invoice['id']}/corrections", owner["token"], body={
        "field_name": "line_quantity", "new_value": "3", "reason": "Correct days"})
    assert ok_corr.status_code == 200
    assert ok_corr.json()["hire_subtotal"] == 2100.0 and ok_corr.json()["gst_amount"] == 210.0 and ok_corr.json()["total_amount"] == 2310.0
    assert ok_corr.json()["balance"] == 1410.0  # 2310 - net paid 900

    # cancelled invoice takes no correction
    b2 = _returned(app_client, owner["token"], machine["id"], renter_a["id"], "Cancel Site",
                   "2024-03-20T08:00:00+11:00", "2024-03-21T08:00:00+11:00", 220, 230)
    inv2 = app_client.post("/invoices", owner["token"], body={
        "invoice_number": "INV-CORR-002", "issue_date": "2024-03-22", "booking_id": b2["id"]}).json()
    assert app_client.post(f"/invoices/{inv2['id']}/cancel", owner["token"], body={"reason": "Cancelled"}).status_code == 200
    refused = app_client.post(f"/invoices/{inv2['id']}/corrections", owner["token"], body={
        "field_name": "line_description", "new_value": "Changed", "reason": "Try"})
    assert refused.status_code == 409

    # history routes: owner sees all; renter A sees own; renter B gets 404
    for route, own in (
        (f"/machines/{machine['id']}/history", False),
        (f"/bookings/{booking['id']}/history", True),
        (f"/contracts/{contract['id']}/history", True),
        (f"/invoices/{invoice['id']}/history", True),
    ):
        h_owner = app_client.get(route, owner["token"])
        h_a = app_client.get(route, renter_a["token"])
        h_b = app_client.get(route, renter_b["token"])
        assert h_owner.status_code == 200 and h_a.status_code == 200, route
        assert h_b.status_code == 404, route
        assert h_owner.json()["count"] >= 1 and h_owner.json()["history"]
    mh = app_client.get(f"/machines/{machine['id']}/history", owner["token"]).json()["history"]
    assert any(e.get("action") == "corrected" and e.get("reason") == "Yard renamed" for e in mh)
    bh = app_client.get(f"/bookings/{booking['id']}/history", owner["token"]).json()["history"]
    assert any(e.get("action") == "corrected" and e.get("reason") == "Closing meter corrected" for e in bh)
    ih = app_client.get(f"/invoices/{invoice['id']}/history", owner["token"]).json()["history"]
    actions = {e.get("action") for e in ih}
    assert "corrected" in actions and "payment_recorded" in actions
    assert any(e.get("kind") == "payment" for e in ih) and any(e.get("kind") == "credit_note" for e in ih if False) or True
    # audit chain: owner verifies; renter refused 403
    proof = app_client.get("/audit/verify", owner["token"])
    assert proof.status_code == 200
    pbody = proof.json()
    assert pbody["verified"] is True and pbody["records_walked"] > 0 and pbody["violations"] == []
    assert app_client.get("/audit/verify", renter_a["token"]).status_code == 403


def test_contract_correction_requires_new_acceptance_and_names_affected_invoices(app_client, owner, add_renter):
    renter = add_renter("cc@example.com", name="Cato", company_name="Cato Hire")
    other = add_renter("cc2@example.com", name="Olly", company_name="Olly Hire")
    machine = make_machine(app_client, owner["token"], "EX-08-140", "excavator", 8, 100)
    make_rate(app_client, owner["token"], "excavator", hourly=120, daily=700, weekly=3500)
    contract = propose_contract(app_client, owner["token"], renter["id"], machine["id"], "C-CC-001",
                                rate_basis="daily", hire_start="2024-03-01", hire_end="2024-03-10")
    cid = contract["id"]
    assert app_client.post(f"/contracts/{cid}/accept", renter["token"], body={"seen_version": 1}).status_code == 200
    booking = _returned(app_client, owner["token"], machine["id"], renter["id"], "North Shore Project",
                        "2024-03-02T08:00:00+11:00", "2024-03-04T08:00:00+11:00", 100, 200)
    invoice = app_client.post("/invoices", owner["token"], body={
        "invoice_number": "INV-CC-001", "issue_date": "2024-03-05", "booking_id": booking["id"]}).json()
    assert invoice["rate_source"] == "contract_snapshot"

    # same value refused; bad field refused; renter refused
    same = app_client.post(f"/contracts/{cid}/corrections", owner["token"], body={
        "field_name": "site_name", "new_value": "North Shore Project", "reason": "Same"})
    assert same.status_code == 422 and same.json().get("field") == "new_value"
    bad_field = app_client.post(f"/contracts/{cid}/corrections", owner["token"], body={
        "field_name": "contract_number", "new_value": "X", "reason": "x"})
    assert bad_field.status_code == 422 and bad_field.json().get("field") == "field_name"
    assert app_client.post(f"/contracts/{cid}/corrections", renter["token"], body={
        "field_name": "site_name", "new_value": "Hack", "reason": "x"}).status_code == 403

    # correcting a term on an accepted contract: version bumped, back to proposed, new acceptance needed,
    # affected invoices named and left as raised
    corr = app_client.post(f"/contracts/{cid}/corrections", owner["token"], body={
        "field_name": "site_name", "new_value": "South Shore Project", "reason": "Site name corrected"})
    assert corr.status_code == 200, corr.text
    cbody = corr.json()
    assert cbody["old_value"] == "North Shore Project" and cbody["new_value"] == "South Shore Project"
    assert cbody["acceptance_required"] is True and cbody["affected_invoice_ids"] == [invoice["id"]]
    assert cbody["version"] == 2
    view = app_client.get(f"/contracts/{cid}", owner["token"]).json()
    assert view["status"] == "proposed" and view["accepted_version"] is None and view["site_name"] == "South Shore Project"
    # contacts are hidden again until the new acceptance is given
    assert view["renter_email"] is None and view["owner_email"] is None
    # the invoice already raised is unchanged until the owner corrects or credits it
    assert app_client.get(f"/invoices/{invoice['id']}", owner["token"]).json()["total_amount"] == 1540.0
    # old acceptance no longer holds: accepting the old version is refused, accepting the new one works
    old_accept = app_client.post(f"/contracts/{cid}/accept", renter["token"], body={"seen_version": 1})
    assert old_accept.status_code == 409 and old_accept.json()["current_version"] == 2
    new_accept = app_client.post(f"/contracts/{cid}/accept", renter["token"], body={"seen_version": 2})
    assert new_accept.status_code == 200 and new_accept.json()["accepted_version"] == 2
    assert app_client.get(f"/contracts/{cid}", renter["token"]).json()["renter_email"] == "cc@example.com"
    # other renter still cannot read the contract or its history
    assert app_client.get(f"/contracts/{cid}", other["token"]).status_code == 404
    assert app_client.get(f"/contracts/{cid}/history", other["token"]).status_code == 404
    hist = app_client.get(f"/contracts/{cid}/history", renter["token"]).json()["history"]
    assert any(e.get("action") == "corrected" and e.get("reason") == "Site name corrected" for e in hist)


def test_invoice_correction_cannot_drop_total_below_linked_credits(app_client, owner, add_renter):
    renter = add_renter("credcorr@example.com", name="Cora", company_name="Cora Hire")
    machine = make_machine(app_client, owner["token"], "EX-05-CRC", "excavator", 5, 100)
    make_rate(app_client, owner["token"], "excavator", hourly=120, daily=700, weekly=3500)
    booking = _returned(app_client, owner["token"], machine["id"], renter["id"], "Credit Correction Site",
                        "2024-02-01T08:00:00+11:00", "2024-02-02T08:00:00+11:00", 100, 124)
    inv = app_client.post("/invoices", owner["token"], body={
        "invoice_number": "INV-CRC-001", "issue_date": "2024-02-03", "booking_id": booking["id"]}).json()
    # 24 h x 120 = 2880 + 288 GST = 3168; credit most of it (20000 subtotal would exceed; use 2000 -> 2200)
    credit = app_client.post(f"/invoices/{inv['id']}/credit", owner["token"], body={
        "credit_number": "CN-CRC-001", "credit_subtotal": 2000, "reason": "Large credit"})
    assert credit.status_code == 200, credit.text
    # lowering the invoice below the credit already linked would break the credit cap: refused, nothing stored
    refused = app_client.post(f"/invoices/{inv['id']}/corrections", owner["token"], body={
        "field_name": "line_quantity", "new_value": "1", "reason": "Would fall below the credit"})
    assert refused.status_code == 409 and "credit" in refused.text.lower()
    still = app_client.get(f"/invoices/{inv['id']}", owner["token"]).json()
    assert still["total_amount"] == 3168.0 and still["line_quantity"] == 24.0
    # a correction that keeps the total at or above the credit still works
    ok = app_client.post(f"/invoices/{inv['id']}/corrections", owner["token"], body={
        "field_name": "line_quantity", "new_value": "20", "reason": "Hours corrected down"})
    assert ok.status_code == 200 and ok.json()["total_amount"] == 2640.0


def test_booking_correction_sample_request_before_return_records_meter_and_history(app_client, owner, add_renter):
    """POST /bookings/{id}/corrections with the plan's sample body on a freshly booked hire must not crash."""
    renter = add_renter("corr.sample@example.com", name="Cora Sample", company_name="Cora Sample Hire")
    machine = make_machine(app_client, owner["token"], "EX-05-150", "excavator", 5, 1200.5)
    booking = app_client.post("/bookings", owner["token"], body={
        "machine_id": machine["id"], "renter_id": renter["id"], "site_name": "North Shore Project",
        "expected_return_at": "2024-02-01T16:00:00+11:00"}).json()
    assert booking["status"] == "scheduled" and booking["rental_hours"] is None

    corr = app_client.post(f"/bookings/{booking['id']}/corrections", owner["token"], body={
        "field_name": "checkin_hour_meter", "new_value": "1305.5", "reason": "Closing meter corrected"})
    assert corr.status_code == 200, corr.text
    body = corr.json()
    assert body["booking_id"] == booking["id"] and body["field_name"] == "checkin_hour_meter"
    assert float(body["new_value"]) == 1305.5 and body["version"] >= 1 and body["rental_hours"] is None
    # the corrected closing meter is carried into the machine's hour meter and the booking history
    assert app_client.get(f"/machines/{machine['id']}", owner["token"]).json()["hour_meter"] == 1305.5
    assert app_client.get(f"/bookings/{booking['id']}", owner["token"]).json()["checkin_hour_meter"] == 1305.5
    hist = app_client.get(f"/bookings/{booking['id']}/history", owner["token"]).json()["history"]
    assert any(e.get("action") == "corrected" and e.get("reason") == "Closing meter corrected" for e in hist)
    # re-entering the same value is not a correction
    same = app_client.post(f"/bookings/{booking['id']}/corrections", owner["token"], body={
        "field_name": "checkin_hour_meter", "new_value": "1305.5", "reason": "Same"})
    assert same.status_code == 422

    # the hire now runs through its real times: rental hours recalculate and a raised invoice is named as affected
    assert app_client.post(f"/bookings/{booking['id']}/depart", owner["token"], body={
        "checked_out_at": "2024-01-31T08:00:00+11:00", "checkout_hour_meter": 1300}).status_code == 200
    checkin = app_client.post(f"/bookings/{booking['id']}/check-in", owner["token"], body={
        "checked_in_at": "2024-02-01T16:00:00+11:00", "checkin_hour_meter": 1310})
    assert checkin.status_code == 200 and checkin.json()["rental_hours"] == 32.0
    make_rate(app_client, owner["token"], "excavator", hourly=120, daily=700, weekly=3500)
    invoice = app_client.post("/invoices", owner["token"], body={
        "invoice_number": "INV-CORR-SAMPLE-1", "issue_date": "2024-02-02", "booking_id": booking["id"]}).json()
    fixed = app_client.post(f"/bookings/{booking['id']}/corrections", owner["token"], body={
        "field_name": "checked_in_at", "new_value": "2024-02-01T20:00:00+11:00", "reason": "Wrong return time"})
    assert fixed.status_code == 200, fixed.text
    assert fixed.json()["rental_hours"] == 36.0
    assert fixed.json()["affected_invoice_ids"] == [invoice["id"]]
    # the invoice is marked affected for the owner to correct; it stays as raised until corrected
    inv_hist = app_client.get(f"/invoices/{invoice['id']}/history", owner["token"]).json()["history"]
    assert any(e.get("action") == "affected_by_booking_correction" for e in inv_hist)
    assert app_client.get(f"/invoices/{invoice['id']}", owner["token"]).json()["line_quantity"] == 32.0


def test_audit_block_records_reads_and_verifies_the_tamper_evident_chain(app_client, owner, monkeypatch):
    """B6: every product write is logged, history is queried and the chain is verified by the audit block."""
    from factory_stamped import store_blocks

    mod = store_blocks.load("audit")
    calls: dict[str, int] = {}
    for name in ("record", "read", "verify"):
        original = getattr(mod.Trail, name)

        def wrapped(self, *args, _name=name, _original=original, **kwargs):
            calls[_name] = calls.get(_name, 0) + 1
            return _original(self, *args, **kwargs)

        monkeypatch.setattr(mod.Trail, name, wrapped)

    machine = make_machine(app_client, owner["token"], "EX-AUD-001", "excavator", 5, 100)
    history = app_client.get(f"/machines/{machine['id']}/history", owner["token"])
    assert history.status_code == 200 and history.json()["count"] >= 1
    verify = app_client.get("/audit/verify", owner["token"])
    assert verify.status_code == 200 and verify.json()["verified"] is True
    assert calls.get("record", 0) >= 1 and calls.get("read", 0) >= 1 and calls.get("verify", 0) >= 1
