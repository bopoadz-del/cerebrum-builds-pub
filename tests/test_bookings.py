"""Machines out and machines in: bookings, idempotency, rental hours, overdue, disputes and closed hires."""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from conftest import SINK, mail_text, make_machine, make_rate, wait_for_mail


def _now_sydney(hours: float = 0) -> str:
    return (datetime.now(ZoneInfo("Australia/Sydney")) + timedelta(hours=hours)).isoformat(timespec="seconds")


def test_booking_lifecycle_idempotency_rental_hours_close_and_scope(app_client, owner, add_renter):
    renter_a = add_renter("book.a@example.com", name="Alice", company_name="Alice Hire")
    renter_b = add_renter("book.b@example.com", name="Bob", company_name="Bob Plant")
    machine = make_machine(app_client, owner["token"], "EX-05-050", "excavator", 5, 1200.5)
    make_rate(app_client, owner["token"], "excavator", hourly=120, daily=700, weekly=3500)

    payload = {
        "machine_id": machine["id"], "renter_id": renter_a["id"], "site_name": "North Shore Project",
        "expected_return_at": "2024-02-01T16:00:00+11:00",
    }
    missing = app_client.post("/bookings", owner["token"], body={"machine_id": machine["id"], "renter_id": renter_a["id"], "site_name": "X"})
    assert missing.status_code == 422 and missing.json().get("field") == "expected_return_at"
    created = app_client.post("/bookings", owner["token"], body=payload)
    assert created.status_code == 200, created.text
    booking = created.json()
    assert booking["status"] == "scheduled" and booking["rental_hours"] is None and booking["overdue"] is False
    bid = booking["id"]

    # the same check-out pressed twice counts once: second press is told how the booking stands
    again = app_client.post("/bookings", owner["token"], body=payload)
    assert again.status_code == 409
    assert again.json()["current_state"]["id"] == bid
    assert app_client.get("/bookings", owner["token"]).json()["count"] == 1

    # one open booking per machine: another renter cannot hold the same machine
    busy = app_client.post("/bookings", owner["token"], body={**payload, "renter_id": renter_b["id"]})
    assert busy.status_code == 409 and "open booking" in busy.text.lower()

    # viewer scoping: renter A sees own booking, renter B and an outsider get 404; lists are own only
    assert app_client.get(f"/bookings/{bid}", renter_a["token"]).status_code == 200
    assert app_client.get(f"/bookings/{bid}", renter_b["token"]).status_code == 404
    assert app_client.get("/bookings", renter_a["token"]).json()["count"] == 1
    assert app_client.get("/bookings", renter_b["token"]).json()["count"] == 0
    # renter cannot create, depart, check in or close
    assert app_client.post("/bookings", renter_a["token"], body=payload).status_code == 403

    # check-in before departure is refused
    early = app_client.post(f"/bookings/{bid}/check-in", owner["token"], body={
        "checkin_hour_meter": 1300.5, "checked_in_at": "2024-02-01T16:30:00+11:00"})
    assert early.status_code == 409

    # depart: departure time and handover meter; machine on hire, site location written
    depart_body = {"checked_out_at": "2024-01-25T07:30:00+11:00", "checkout_hour_meter": 1200.5}
    departed = app_client.post(f"/bookings/{bid}/depart", owner["token"], body=depart_body)
    assert departed.status_code == 200, departed.text
    assert departed.json()["status"] == "on_hire" and departed.json()["checked_out_at"] == "2024-01-25T07:30:00+11:00"
    # the same depart pressed twice counts once (idempotent replay)
    dep_again = app_client.post(f"/bookings/{bid}/depart", owner["token"], body=depart_body)
    assert dep_again.status_code == 200 and dep_again.json()["status"] == "on_hire"
    assert app_client.get(f"/machines/{machine['id']}", owner["token"]).json()["status"] == "on_hire"
    cur_loc = app_client.get(f"/machines/{machine['id']}/location", owner["token"]).json()
    assert cur_loc["location_type"] == "site" and cur_loc["site_name"] == "North Shore Project"
    # a different depart on an on-hire booking is a conflict with current state
    diff_dep = app_client.post(f"/bookings/{bid}/depart", owner["token"], body={
        "checked_out_at": "2024-01-26T07:30:00+11:00", "checkout_hour_meter": 1200.5})
    assert diff_dep.status_code == 409

    # cannot cancel once departed: check-in is the only way out
    assert app_client.post(f"/bookings/{bid}/cancel", owner["token"], body={"reason": "Too late"}).status_code == 409

    # check-in refused without the closing hour meter (and without the return time)
    no_meter = app_client.post(f"/bookings/{bid}/check-in", owner["token"], body={"checked_in_at": "2024-02-01T16:30:00+11:00"})
    assert no_meter.status_code == 422 and no_meter.json().get("field") == "checkin_hour_meter"
    no_time = app_client.post(f"/bookings/{bid}/check-in", owner["token"], body={"checkin_hour_meter": 1300.5})
    assert no_time.status_code == 422 and no_time.json().get("field") == "checked_in_at"
    wrong_order = app_client.post(f"/bookings/{bid}/check-in", owner["token"], body={
        "checkin_hour_meter": 1300.5, "checked_in_at": "2024-01-24T16:30:00+11:00"})
    assert wrong_order.status_code == 422 and wrong_order.json().get("field") == "checked_in_at"

    # check-in: closing meter and return time; rental hours calculated from the two times
    checked = app_client.post(f"/bookings/{bid}/check-in", owner["token"], body={
        "checkin_hour_meter": 1300.5, "checked_in_at": "2024-02-01T16:30:00+11:00", "damage_note": "No damage"})
    assert checked.status_code == 200, checked.text
    cbody = checked.json()
    assert cbody["status"] == "returned" and cbody["rental_hours"] == 177.0
    assert cbody["damage_note"] == "No damage"
    # same check-in pressed twice counts once
    checked_again = app_client.post(f"/bookings/{bid}/check-in", owner["token"], body={
        "checkin_hour_meter": 1300.5, "checked_in_at": "2024-02-01T16:30:00+11:00", "damage_note": "No damage"})
    assert checked_again.status_code == 200 and checked_again.json()["rental_hours"] == 177.0
    machine_now = app_client.get(f"/machines/{machine['id']}", owner["token"]).json()
    assert machine_now["status"] == "available" and machine_now["hour_meter"] == 1300.5
    loc_after = app_client.get(f"/machines/{machine['id']}/location", owner["token"]).json()
    assert loc_after["location_type"] == "yard"

    # renter sees rental hours and overdue state; booking list filter
    seen = app_client.get(f"/bookings/{bid}", renter_a["token"]).json()
    assert seen["rental_hours"] == 177.0 and seen["status"] == "returned"
    assert app_client.get("/bookings?status=returned", owner["token"]).json()["count"] == 1
    assert app_client.get("/bookings?status=bogus", owner["token"]).status_code == 422

    # close the returned hire; a closed hire takes no new work
    no_reason = app_client.post(f"/bookings/{bid}/close", owner["token"], body={})
    assert no_reason.status_code == 422 and no_reason.json().get("field") == "reason"
    closed = app_client.post(f"/bookings/{bid}/close", owner["token"], body={"reason": "Hire completed"})
    assert closed.status_code == 200 and closed.json()["status"] == "closed"
    assert app_client.post(f"/bookings/{bid}/close", owner["token"], body={"reason": "Again"}).status_code == 409
    assert app_client.post(f"/bookings/{bid}/depart", owner["token"], body=depart_body).status_code == 409
    assert app_client.post(f"/bookings/{bid}/cancel", owner["token"], body={"reason": "x"}).status_code == 409
    assert app_client.post(f"/bookings/{bid}/check-in", owner["token"], body={
        "checkin_hour_meter": 1301, "checked_in_at": "2024-02-02T10:00:00+11:00"}).status_code == 409


def test_cancel_before_departure_and_overdue_notice_with_grace(app_client, owner, add_renter):
    renter = add_renter("overdue@example.com", name="Olive", company_name="Olive Earthworks")
    machine = make_machine(app_client, owner["token"], "RB-01", "roller_compactor", 9, 200)
    make_rate(app_client, owner["token"], "roller_compactor")

    # cancel a scheduled hold before the machine leaves: hold released, machine stays available
    hold = app_client.post("/bookings", owner["token"], body={
        "machine_id": machine["id"], "renter_id": renter["id"], "site_name": "Site Hold",
        "expected_return_at": _now_sydney(48)}).json()
    cancelled = app_client.post(f"/bookings/{hold['id']}/cancel", owner["token"], body={"reason": "Customer postponed the hire"})
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
    assert app_client.post(f"/bookings/{hold['id']}/cancel", owner["token"], body={"reason": "Again"}).status_code == 409
    assert app_client.get(f"/machines/{machine['id']}", owner["token"]).json()["status"] == "available"

    # overdue: expected return + 24h grace already passed
    SINK.mailbox.clear()
    b = app_client.post("/bookings", owner["token"], body={
        "machine_id": machine["id"], "renter_id": renter["id"], "site_name": "Overdue Site",
        "expected_return_at": _now_sydney(-30)}).json()
    dep = app_client.post(f"/bookings/{b['id']}/depart", owner["token"], body={
        "checked_out_at": _now_sydney(-40), "checkout_hour_meter": 200})
    assert dep.status_code == 200
    assert app_client.get(f"/bookings/{b['id']}", owner["token"]).json()["overdue"] is True
    notice = app_client.post(f"/bookings/{b['id']}/overdue-notice", owner["token"])
    assert notice.status_code == 200, notice.text
    nbody = notice.json()
    assert nbody["overdue"] is True and nbody["notification_sent"] is True and nbody["overdue_notified_at"]
    # notice went to the renter's held email, observed at the sink (stored first, delivered by the worker)
    msg = wait_for_mail(lambda m: "Hire overdue" in mail_text(m) and "overdue@example.com" in ",".join(m["to"]))
    assert msg is not None, "overdue notice was not delivered to the renter's held email"
    # pressing it again does not send a second notice
    second = app_client.post(f"/bookings/{b['id']}/overdue-notice", owner["token"])
    assert second.status_code == 200 and second.json()["notification_sent"] is False
    assert second.json()["overdue_notified_at"] == nbody["overdue_notified_at"]
    # return the machine; a hire not yet past the grace is refused an overdue notice
    app_client.post(f"/bookings/{b['id']}/check-in", owner["token"], body={
        "checkin_hour_meter": 210, "checked_in_at": _now_sydney(0)})

    fresh = app_client.post("/bookings", owner["token"], body={
        "machine_id": machine["id"], "renter_id": renter["id"], "site_name": "Fresh Site",
        "expected_return_at": _now_sydney(10)}).json()
    app_client.post(f"/bookings/{fresh['id']}/depart", owner["token"], body={
        "checked_out_at": _now_sydney(-1), "checkout_hour_meter": 210})
    early = app_client.post(f"/bookings/{fresh['id']}/overdue-notice", owner["token"])
    assert early.status_code == 409 and "not overdue" in early.text.lower()
    # overdue notice on a scheduled (not on-hire) booking is a conflict
    app_client.post(f"/bookings/{fresh['id']}/check-in", owner["token"], body={
        "checkin_hour_meter": 220, "checked_in_at": _now_sydney(1)})
    sched = app_client.post("/bookings", owner["token"], body={
        "machine_id": machine["id"], "renter_id": renter["id"], "site_name": "Sched Site",
        "expected_return_at": _now_sydney(48)}).json()
    wrong_state = app_client.post(f"/bookings/{sched['id']}/overdue-notice", owner["token"])
    assert wrong_state.status_code == 409


def test_disputes_and_decisions_create_linked_credit_and_record_one_person(app_client, owner, add_renter):
    renter = add_renter("dispute@example.com", name="Dana", company_name="Dana Civil")
    other = add_renter("other@example.com", name="Otto", company_name="Otto Hire")
    machine = make_machine(app_client, owner["token"], "EX-10-060", "excavator", 10, 500)
    make_rate(app_client, owner["token"], "excavator", hourly=120, daily=700, weekly=3500)
    b = app_client.post("/bookings", owner["token"], body={
        "machine_id": machine["id"], "renter_id": renter["id"], "site_name": "Dispute Site",
        "expected_return_at": "2024-02-01T16:00:00+11:00"}).json()
    app_client.post(f"/bookings/{b['id']}/depart", owner["token"], body={
        "checked_out_at": "2024-01-25T07:30:00+11:00", "checkout_hour_meter": 500})
    app_client.post(f"/bookings/{b['id']}/check-in", owner["token"], body={
        "checkin_hour_meter": 600, "checked_in_at": "2024-02-01T16:30:00+11:00"})
    invoice = app_client.post("/invoices", owner["token"], body={
        "invoice_number": "INV-DISP-001", "issue_date": "2024-02-05", "booking_id": b["id"]})
    assert invoice.status_code == 200, invoice.text
    inv = invoice.json()
    assert inv["line_quantity"] == 177.0 and inv["line_unit_rate"] == 120.0
    assert inv["hire_subtotal"] == 21240.0 and inv["gst_amount"] == 2124.0 and inv["total_amount"] == 23364.0

    # renter raises a dispute on their own booking; another renter gets 404
    raised = app_client.post(f"/bookings/{b['id']}/disputes", renter["token"], body={"reason": "Machine arrived two days late"})
    assert raised.status_code == 200, raised.text
    dispute = raised.json()
    assert dispute["status"] == "open" and dispute["raised_by_role"] == "renter"
    assert app_client.post(f"/bookings/{b['id']}/disputes", other["token"], body={"reason": "Not mine"}).status_code == 404
    # another open dispute on the same booking is a conflict
    assert app_client.post(f"/bookings/{b['id']}/disputes", owner["token"], body={"reason": "Again"}).status_code == 409

    # renter cannot decide; owner decides for the renter with a credit amount
    assert app_client.post(f"/disputes/{dispute['id']}/decide", renter["token"], body={"decision": "for_renter", "reason": "x"}).status_code == 403
    decided = app_client.post(f"/disputes/{dispute['id']}/decide", owner["token"], body={
        "decision": "for_renter", "reason": "Late delivery confirmed", "credit_amount": 200})
    assert decided.status_code == 200, decided.text
    dbody = decided.json()
    assert dbody["status"] == "decided" and dbody["decision"] == "for_renter" and dbody["credit_note_id"]
    # decision twice is a conflict
    assert app_client.post(f"/disputes/{dispute['id']}/decide", owner["token"], body={"decision": "for_owner", "reason": "x"}).status_code == 409
    # credit note capped: another for_renter credit cannot exceed the remaining total less existing credits
    raised2 = app_client.post(f"/bookings/{b['id']}/disputes", owner["token"], body={"reason": "Owner raises too"}).json()
    too_much = app_client.post(f"/disputes/{raised2['id']}/decide", owner["token"], body={
        "decision": "for_renter", "reason": "Too much", "credit_amount": 999999})
    assert too_much.status_code == 409
    # owner raised it and owner decides it: the record says one and the same person did both
    own_decision = app_client.post(f"/disputes/{raised2['id']}/decide", owner["token"], body={
        "decision": "for_owner", "reason": "No credit due"})
    assert own_decision.status_code == 200 and own_decision.json()["credit_note_id"] is None
    hist = app_client.get(f"/bookings/{b['id']}/history", owner["token"]).json()["history"]
    disputes = [e for e in hist if e.get("kind") == "dispute"]
    assert any(d.get("same_person_decided") is True and d.get("decision") == "for_owner" for d in disputes)
    assert any(d.get("same_person_decided") is False and d.get("decision") == "for_renter" for d in disputes)
    # invoice balance now reflects the credit from the dispute
    bal = app_client.get(f"/invoices/{inv['id']}/balance", owner["token"]).json()
    assert bal["credits_total"] >= 200.0 and bal["balance"] == round(bal["total_amount"] - bal["amount_paid"] - bal["credits_total"], 2)
    # a closed hire takes no new work (including a new dispute), only a recorded owner correction
    assert app_client.post(f"/bookings/{b['id']}/close", owner["token"], body={"reason": "Hire closed"}).status_code == 200
    closed_dispute = app_client.post(f"/bookings/{b['id']}/disputes", owner["token"], body={"reason": "Too late"})
    assert closed_dispute.status_code == 409 and closed_dispute.json()["current_state"]["status"] == "closed"
    assert app_client.post(f"/bookings/{b['id']}/corrections", owner["token"], body={
        "field_name": "damage_note", "new_value": "Chipped bucket", "reason": "Damage noted late"}).status_code == 200


def test_transaction_state_machine_mirrors_booking_and_contract_lifecycles(app_client, owner, renter, monkeypatch):
    """B7: booking steps mirror on the order vertical and contract steps on the transaction vertical."""
    from factory_stamped import store_blocks

    calls: list[dict] = []
    real_run = store_blocks.run

    def spy(block_id, /, **kwargs):
        if block_id == "transaction_state_machine":
            calls.append(dict(kwargs))
        return real_run(block_id, **kwargs)

    monkeypatch.setattr(store_blocks, "run", spy)
    machine = make_machine(app_client, owner["token"], "EX-SM-001", "excavator", 5, 100)
    make_rate(app_client, owner["token"], "excavator", hourly=120, daily=700, weekly=3500)
    booking = app_client.post("/bookings", owner["token"], body={
        "machine_id": machine["id"], "renter_id": renter["id"], "site_name": "State Site",
        "expected_return_at": "2024-03-05T16:00:00+11:00"})
    assert booking.status_code == 200, booking.text
    bid = booking.json()["id"]
    departed = app_client.post(f"/bookings/{bid}/depart", owner["token"], body={
        "checked_out_at": "2024-03-01T07:00:00+11:00", "checkout_hour_meter": 100})
    assert departed.status_code == 200, departed.text

    contract = app_client.post("/contracts", owner["token"], body={
        "contract_number": "C-SM-001", "renter_id": renter["id"], "machine_id": machine["id"],
        "rate_basis": "daily", "hire_start": "2024-04-01", "hire_end": "2024-04-05",
        "site_name": "State Contract Site", "terms": "Dry hire."})
    assert contract.status_code == 200, contract.text
    accepted = app_client.post(f"/contracts/{contract.json()['id']}/accept", renter["token"], body={"seen_version": 1})
    assert accepted.status_code == 200, accepted.text

    assert calls
    assert {c.get("vertical") for c in calls} >= {"order", "transaction"}
    order_events = {c.get("event") for c in calls if c.get("vertical") == "order"}
    assert {"accept", "prepare_done", "pickup"} <= order_events
    transaction_events = {c.get("event") for c in calls if c.get("vertical") == "transaction"}
    assert {"post_offers", "accept_offer"} <= transaction_events
    assert all(c.get("transition_id") for c in calls)
    assert {"provider", "customer"} <= {c.get("actor") for c in calls}
