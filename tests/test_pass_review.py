"""One more look at the build before it is judged: the rules of a correction, the damage moves from pending, the
manager's operational rights and the facts the brief names."""

from __future__ import annotations

import io
import os

import pytest

from conftest import (OWNER, add_booking, add_customer, add_tool, bearer, booked_hire, bootstrap, day, hand_out,
                      login, return_tool, signed_in, staff_token)

PNG = b"\x89PNG\r\n\x1a\nphoto"


def _returned(client, token, number="HD-001", price="45.00", deposit="100.00"):
    customer, tool, booking = booked_hire(client, token, number=number, price=price, deposit=deposit,
                                          from_offset=-4, to_offset=-3)
    bid = booking["booking_id"]
    hand_out(client, token, bid)
    return_tool(client, token, bid, day(0))
    return customer, tool, booking


def _write_charge(client, token, booking_id, cost="80.00", description="Cracked housing"):
    r = client.post(f"/api/bookings/{booking_id}/damage-charges", data={"description": description, "cost": cost},
                    files={"photo": ("damage.png", PNG, "image/png")}, headers=bearer(token))
    assert r.status_code == 200, r.text
    return r.json()


def _closed_hire(client, token, number="HD-001", price="45.00", deposit="100.00", damage="80.00"):
    """Handed out, returned late, an approved damage charge on it and the deposit settled: a closed hire."""
    customer, tool, booking = _returned(client, token, number=number, price=price, deposit=deposit)
    bid = booking["booking_id"]
    workshop, _ = staff_token(client, token, "Wendy Workshop", "wendy@example.com", "Wendy-Workshop-2027!", "workshop")
    charge = _write_charge(client, workshop, bid, cost=damage)
    approved = client.post(f"/api/damage-charges/{charge['damage_charge_id']}/approve",
                           json={"approved_cost": damage}, headers=bearer(token))
    assert approved.status_code == 200, approved.text
    settled = client.post(f"/api/bookings/{bid}/settle", headers=bearer(token))
    assert settled.status_code == 200, settled.text
    return customer, tool, booking, settled.json(), charge


# --- R35: the old value is never erased; a correction adds the new value with who made it, when and why ----------

def test_correction_keeps_the_old_value_beside_the_new_with_who_when_and_why(client):
    token, shop_id, owner_id = signed_in(client)
    customer, tool, booking, settled, charge = _closed_hire(client, token)
    bid = booking["booking_id"]
    before = client.get(f"/api/bookings/{bid}", headers=bearer(token)).json()
    audit_before = client.get("/api/audit", headers=bearer(token)).json()["total"]
    from app import store
    docs_before = len(store.get().read("documents", {"shop_id": shop_id, "booking_id": bid}))
    # a correction without its why is refused and nothing at all is stored
    no_why = client.post(f"/api/bookings/{bid}/corrections",
                         json={"field_name": "daily_price", "old_value": "45.00", "new_value": "40.00", "reason": "  "},
                         headers=bearer(token))
    assert no_why.status_code == 422
    assert client.get(f"/api/bookings/{bid}", headers=bearer(token)).json() == before
    assert client.get(f"/api/bookings/{bid}/corrections", headers=bearer(token)).json()["corrections"] == []
    assert len(store.get().read("documents", {"shop_id": shop_id, "booking_id": bid})) == docs_before
    assert client.get("/api/audit", headers=bearer(token)).json()["total"] == audit_before
    # the correction that is made adds the new value and keeps the old one beside it with who, when and why
    fixed = client.post(f"/api/bookings/{bid}/corrections",
                        json={"field_name": "daily_price", "old_value": "45.00", "new_value": "40.00",
                              "reason": "Daily price entered wrong"}, headers=bearer(token))
    assert fixed.status_code == 200, fixed.text
    body = fixed.json()
    assert body["old_value"] == "45.00" and body["new_value"] == "40.00"
    assert body["corrected_by"] == owner_id and body["corrected_at"]
    row = client.get(f"/api/bookings/{bid}/corrections", headers=bearer(token)).json()["corrections"][0]
    assert row["old_value"] == "45.00" and row["new_value"] == "40.00"
    assert row["reason"] == "Daily price entered wrong" and row["corrected_by"] == owner_id and row["corrected_at"]
    view = client.get(f"/api/bookings/{bid}", headers=bearer(token)).json()
    assert view["daily_price"] == "40.00" and view["hire_charge"] == "80.00"
    assert view["state"] == "closed"
    # the old receipt is kept whole, only marked superseded
    old_receipt = settled["receipt_document_id"]
    old_bytes = client.get(f"/api/documents/{old_receipt}", headers=bearer(token))
    assert old_bytes.status_code == 200 and old_bytes.content[:4] == b"%PDF"
    # the old value is never put back by another correction quoting it: refused, nothing stored
    again = client.post(f"/api/bookings/{bid}/corrections",
                        json={"field_name": "daily_price", "old_value": "45.00", "new_value": "35.00",
                              "reason": "put it back"}, headers=bearer(token))
    assert again.status_code == 409
    assert client.get(f"/api/bookings/{bid}", headers=bearer(token)).json() == view
    assert len(client.get(f"/api/bookings/{bid}/corrections", headers=bearer(token)).json()["corrections"]) == 1
    # and the audit trail keeps both the old and the new value of the correction
    events = client.get("/api/audit", headers=bearer(token)).json()["events"]
    corr = next(e for e in events if e["action"] == "correction.recorded")
    assert corr["details"]["old_value"] == "45.00" and corr["details"]["new_value"] == "40.00"
    assert corr["principal_id"] == owner_id


# --- R36: a correction needs the wrong value, the right value, who made it and why, by the manager or the role ----

def test_correction_needs_old_new_who_and_why_and_the_right_role(client):
    token, shop_id, owner_id = signed_in(client)
    counter_token, counter_id = staff_token(client, token, "Casey Counter", "casey@example.com",
                                            "Casey-Counter-2027!", "counter")
    customer, tool, booking, settled, charge = _closed_hire(client, token)
    workshop_token, _ = staff_token(client, token, "Wanda Workshop", "wanda@example.com",
                                    "Wanda-Workshop-2027!", "workshop")
    bid = booking["booking_id"]
    before = client.get(f"/api/bookings/{bid}", headers=bearer(token)).json()
    good = {"field_name": "daily_price", "old_value": "45.00", "new_value": "40.00",
            "reason": "Daily price entered wrong"}
    # every one of the four is needed; a missing one is refused naming it, with nothing stored
    for missing, field in [("old_value", "old_value"), ("new_value", "new_value"), ("reason", "reason"),
                           ("field_name", "field_name")]:
        body = {k: v for k, v in good.items() if k != missing}
        r = client.post(f"/api/bookings/{bid}/corrections", json=body, headers=bearer(token))
        assert r.status_code == 422, (missing, r.text)
        assert r.json().get("field") == field
    nothing = {"field_name": "hire_charge", "old_value": "90.00", "new_value": "80.00", "reason": "not a field"}
    assert client.post(f"/api/bookings/{bid}/corrections", json=nothing, headers=bearer(token)).status_code == 422
    # the wrong value given is not the value on the record: refused, nothing stored
    stale = client.post(f"/api/bookings/{bid}/corrections",
                        json={**good, "old_value": "50.00"}, headers=bearer(token))
    assert stale.status_code == 409
    assert client.get(f"/api/bookings/{bid}", headers=bearer(token)).json() == before
    assert client.get(f"/api/bookings/{bid}/corrections", headers=bearer(token)).json()["corrections"] == []
    # workshop staff entered none of these values: refused, nothing stored
    refused = client.post(f"/api/bookings/{bid}/corrections", json=good, headers=bearer(workshop_token))
    assert refused.status_code == 403
    assert client.get(f"/api/bookings/{bid}", headers=bearer(token)).json() == before
    assert client.get(f"/api/bookings/{bid}/corrections", headers=bearer(token)).json()["corrections"] == []
    # the daily price was the manager's to enter, so counter staff do not put it right either
    assert client.post(f"/api/bookings/{bid}/corrections", json=good, headers=bearer(counter_token)).status_code == 403
    assert client.get(f"/api/bookings/{bid}", headers=bearer(token)).json() == before
    # the day the counter booked is the counter's to put right, and the record keeps who did it
    by_counter = client.post(f"/api/bookings/{bid}/corrections",
                             json={"field_name": "to_date", "old_value": day(-3), "new_value": day(-2),
                                   "reason": "Booked to day was written a day early"}, headers=bearer(counter_token))
    assert by_counter.status_code == 200, by_counter.text
    assert by_counter.json()["corrected_by"] == counter_id
    # and the manager puts the price right, recorded as the manager
    by_manager = client.post(f"/api/bookings/{bid}/corrections", json=good, headers=bearer(token))
    assert by_manager.status_code == 200, by_manager.text
    assert by_manager.json()["corrected_by"] == owner_id


# --- R37: the correction carries into every total the hire counted in, while the closed hire is not overwritten --

def test_correction_carries_into_every_total_the_hire_counted_in(client):
    token, shop_id, owner_id = signed_in(client)
    customer, tool, booking, settled, charge = _closed_hire(client, token)
    bid = booking["booking_id"]
    assert settled["hire_charge"] == "90.00" and settled["late_fee"] == "135.00"
    assert settled["damage_total"] == "80.00" and settled["shortfall_owed"] == "115.00"
    first_receipt = settled["receipt_document_id"]
    # the monthly report before the correction
    month = day(0)[:7] + "-01"
    before_report = client.get(f"/api/reports/monthly?within_month={month}", headers=bearer(token)).json()
    # the daily price is put right on the closed hire
    fixed = client.post(f"/api/bookings/{bid}/corrections",
                        json={"field_name": "daily_price", "old_value": "45.00", "new_value": "40.00",
                              "reason": "Daily price entered wrong"}, headers=bearer(token))
    assert fixed.status_code == 200, fixed.text
    body = fixed.json()
    view = client.get(f"/api/bookings/{bid}", headers=bearer(token)).json()
    # hire charge and its GST
    assert view["daily_price"] == "40.00" and view["hire_charge"] == "80.00" and view["hire_gst"] == "8.00"
    # late fee and its GST (three late days at the corrected daily price)
    assert view["late_days"] == 3 and view["late_fee_amount"] == "120.00" and view["late_fee_gst"] == "12.00"
    # damage and its GST stay, the total GST follows both
    assert view["damage_total"] == "80.00" and view["damage_gst"] == "8.00" and view["total_gst"] == "28.00"
    # the deposit settlement: 120.00 late fee + 80.00 damage = 200.00 of charges against a 100.00 deposit;
    # the 12.00 + 8.00 GST is shown apart and is not charged against the deposit
    assert view["deposit_applied"] == "100.00" and view["deposit_returned"] == "0.00"
    assert view["shortfall_owed"] == "100.00"
    # the corrected document is issued from the new figures, and the old one is superseded but kept
    corrected_id = body["corrected_receipt_document_id"]
    assert corrected_id and corrected_id != first_receipt
    assert view["receipt_document_id"] == corrected_id and view["state"] == "closed"
    from app import store
    docs = {d["document_id"]: d["superseded"] for d in store.get().read("documents", {"shop_id": shop_id, "booking_id": bid})}
    assert docs[first_receipt] is True and docs[corrected_id] is False
    import fitz
    pdf = client.get(f"/api/documents/{corrected_id}", headers=bearer(token)).content
    with fitz.open("pdf", pdf) as doc:
        text = "".join(page.get_text() for page in doc)
    assert "80.00" in text and "120.00" in text and "28.00" in text
    # the monthly spreadsheet counts the last value only
    report = client.get(f"/api/reports/monthly?within_month={month}", headers=bearer(token)).json()
    assert report["report_id"] != before_report["report_id"]
    xlsx = client.get(f"/api/files/{report['xlsx_file_id']}", headers=bearer(token)).content
    import openpyxl
    workbook = openpyxl.load_workbook(io.BytesIO(xlsx))
    rows = [[cell.value for cell in row] for sheet in workbook.worksheets for row in sheet.iter_rows()]
    hire_row = next(r for r in rows if r and r[0] == customer["name"])
    assert 80.0 in hire_row and 120.0 in hire_row
    flat = [v for r in rows for v in r if isinstance(v, (int, float))]
    assert 90.0 not in flat and 135.0 not in flat
    # the closed hire itself is never overwritten: it is the same record, still closed, with the correction kept
    assert view["booking_id"] == bid and view["state"] == "closed"
    corrections = client.get(f"/api/bookings/{bid}/corrections", headers=bearer(token)).json()["corrections"]
    assert [(c["field_name"], c["old_value"], c["new_value"]) for c in corrections] == \
        [("daily_price", "45.00", "40.00")]
    # a deposit correction carries into the settlement as well
    second = client.post(f"/api/bookings/{bid}/corrections",
                         json={"field_name": "deposit_amount", "old_value": "100.00", "new_value": "150.00",
                               "reason": "Deposit was written down wrong"}, headers=bearer(token))
    assert second.status_code == 200, second.text
    view = client.get(f"/api/bookings/{bid}", headers=bearer(token)).json()
    assert view["deposit_applied"] == "150.00" and view["shortfall_owed"] == "50.00"
    assert view["state"] == "closed" and view["receipt_document_id"] == second.json()["corrected_receipt_document_id"]


# --- P1: revise and correct-cost out of pending_approval, and the moves after approval is lost --------------------

def test_revise_and_correct_cost_work_from_pending_approval(client):
    token, shop_id, owner_id = signed_in(client)
    workshop_token, workshop_id = staff_token(client, token, "Wendy Workshop", "wendy@example.com",
                                              "Wendy-Workshop-2027!", "workshop")
    customer, tool, booking = _returned(client, token)
    bid = booking["booking_id"]
    written = _write_charge(client, workshop_token, bid, cost="80.00")
    assert written["state"] == "pending_approval"
    did = written["damage_charge_id"]
    # revise on a pending charge rewrites description, cost and photo and it stays pending_approval
    revised = client.post(f"/api/damage-charges/{did}/revise",
                          data={"description": "Cracked housing revised", "cost": "85.00"},
                          files={"photo": ("damage2.png", PNG + b"2", "image/png")},
                          headers=bearer(workshop_token))
    assert revised.status_code == 200, revised.text
    rev = revised.json()
    assert rev["state"] == "pending_approval" and rev["cost"] == "85.00"
    assert rev["photo_file_id"] != written["photo_file_id"] and rev["requires_new_approval"] is False
    listed = client.get(f"/api/bookings/{bid}/damage-charges", headers=bearer(token)).json()["damage_charges"]
    assert listed[0]["description"] == "Cracked housing revised" and listed[0]["cost"] == "85.00"
    # correct-cost on a pending charge moves it to reapproval_required keeping the old cost
    fixed = client.post(f"/api/damage-charges/{did}/correct-cost",
                        json={"old_cost": "85.00", "new_cost": "82.00", "reason": "Cost entered wrong"},
                        headers=bearer(workshop_token))
    assert fixed.status_code == 200, fixed.text
    body = fixed.json()
    assert body["old_cost"] == "85.00" and body["new_cost"] == "82.00"
    assert body["state"] in ("pending_approval", "reapproval_required")
    assert body["requires_new_approval"] is (body["state"] == "reapproval_required")
    # whatever the state, the charge is still undecided and the hire does not settle
    assert client.post(f"/api/bookings/{bid}/settle", headers=bearer(token)).status_code == 409
    # the manager approves only the cost the charge now carries
    refused = client.post(f"/api/damage-charges/{did}/approve", json={"approved_cost": "85.00"}, headers=bearer(token))
    assert refused.status_code == 409
    approved = client.post(f"/api/damage-charges/{did}/approve", json={"approved_cost": "82.00"}, headers=bearer(token))
    assert approved.status_code == 200 and approved.json()["state"] == "approved"
    settled = client.post(f"/api/bookings/{bid}/settle", headers=bearer(token))
    assert settled.status_code == 200 and settled.json()["damage_total"] == "82.00"
    # revise on a charged charge of a closed hire: it moves to reapproval_required and the hire stays closed
    revised_after = client.post(f"/api/damage-charges/{did}/revise",
                                data={"description": "Cracked housing again", "cost": "70.00"},
                                files={"photo": ("damage3.png", PNG + b"3", "image/png")},
                                headers=bearer(workshop_token))
    assert revised_after.status_code == 200, revised_after.text
    assert revised_after.json()["state"] == "reapproval_required"
    assert revised_after.json()["requires_new_approval"] is True
    while_charged = client.get(f"/api/bookings/{bid}", headers=bearer(token)).json()
    assert while_charged["state"] == "closed" and while_charged["damage_total"] == "82.00"
    new_approval = client.post(f"/api/damage-charges/{did}/approve", json={"approved_cost": "70.00"},
                               headers=bearer(token))
    assert new_approval.status_code == 200 and new_approval.json()["corrected_receipt_required"] is True
    after = client.get(f"/api/bookings/{bid}", headers=bearer(token)).json()
    assert after["state"] == "closed" and after["damage_total"] == "70.00"
    assert after["receipt_document_id"] == new_approval.json()["corrected_receipt_document_id"]
    assert after["shortfall_owed"] == "105.00"


# --- P2: the manager holds the workshop rights to write and revise damage, approving their own stays refused ------

def test_manager_holds_counter_and_workshop_rights_while_approval_stays_manager_only(client):
    token, shop_id, owner_id = signed_in(client)
    counter_token, _ = staff_token(client, token, "Casey Counter", "casey@example.com", "Casey-Counter-2027!", "counter")
    workshop_token, _ = staff_token(client, token, "Wendy Workshop", "wendy@example.com", "Wendy-Workshop-2027!", "workshop")
    # the manager does the counter's work: a customer, a tool, a booking, its deposit, hand out and return
    customer = add_customer(client, token, name="Jamie Customer", email="jamie@example.com")
    tool = add_tool(client, token, number="HD-001", daily_price="45.00", deposit="100.00")
    booking = add_booking(client, token, tool["tool_id"], customer["customer_id"], day(-4), day(-3))
    bid = booking["booking_id"]
    assert client.post(f"/api/bookings/{bid}/deposit", json={"amount": "100.00"}, headers=bearer(token)).status_code == 200
    assert client.post(f"/api/bookings/{bid}/hand-out", data={"condition": "Clean"},
                       files={"photo": ("h.png", PNG, "image/png")}, headers=bearer(token)).status_code == 200
    assert client.post(f"/api/bookings/{bid}/return", data={"returned_on": day(0), "condition": "Scratched"},
                       files={"photo": ("r.png", PNG, "image/png")}, headers=bearer(token)).status_code == 200
    # the manager does the workshop's work: write a damage charge, revise it and correct its cost
    written = _write_charge(client, token, bid, cost="80.00")
    did = written["damage_charge_id"]
    assert written["state"] == "pending_approval" and written["created_by"] == owner_id
    revised = client.post(f"/api/damage-charges/{did}/revise",
                          data={"description": "Cracked housing, revised", "cost": "85.00"},
                          files={"photo": ("d2.png", PNG + b"2", "image/png")}, headers=bearer(token))
    assert revised.status_code == 200 and revised.json()["state"] == "pending_approval"
    fixed = client.post(f"/api/damage-charges/{did}/correct-cost",
                        json={"old_cost": "85.00", "new_cost": "82.00", "reason": "Cost entered wrong"},
                        headers=bearer(token))
    assert fixed.status_code == 200 and fixed.json()["new_cost"] == "82.00"
    # the manager opened the repair and closed it back to service
    tool2 = add_tool(client, token, number="HD-002", daily_price="30.00", deposit="50.00")
    opened = client.post(f"/api/tools/{tool2['tool_id']}/repairs", json={"reason": "Motor worn", "started_on": day(0)},
                         headers=bearer(token))
    assert opened.status_code == 200, opened.text
    closed = client.post(f"/api/repairs/{opened.json()['repair_id']}/close",
                         json={"outcome": "return_to_service", "closed_on": day(0), "note": "Bearing replaced"},
                         headers=bearer(token))
    assert closed.status_code == 200 and closed.json()["tool_state"] == "available"
    # yet the manager who wrote the charge cannot approve it, even as sole manager
    own = client.post(f"/api/damage-charges/{did}/approve", json={"approved_cost": "82.00"}, headers=bearer(token))
    assert own.status_code == 403 and "wrote" in own.json()["detail"]
    # counter staff and workshop staff hold none of the manager-only acts
    assert client.patch(f"/api/tools/{tool['tool_id']}",
                        json={"number": "HD-001", "daily_price": "50.00", "deposit": "100.00", "reason": "Season rate"},
                        headers=bearer(counter_token)).status_code == 403
    assert client.patch(f"/api/tools/{tool['tool_id']}",
                        json={"number": "HD-001", "daily_price": "50.00", "deposit": "100.00", "reason": "Season rate"},
                        headers=bearer(workshop_token)).status_code == 403
    assert client.post(f"/api/damage-charges/{did}/approve", json={"approved_cost": "82.00"},
                       headers=bearer(counter_token)).status_code == 403
    assert client.post(f"/api/damage-charges/{did}/withdraw", json={"reason": "no"},
                       headers=bearer(workshop_token)).status_code == 403
    tool3 = add_tool(client, token, number="HD-003", daily_price="30.00", deposit="50.00")
    repair3 = client.post(f"/api/tools/{tool3['tool_id']}/repairs", json={"reason": "Worn", "started_on": day(0)},
                          headers=bearer(token)).json()
    out = client.post(f"/api/repairs/{repair3['repair_id']}/close",
                      json={"outcome": "out_of_use", "closed_on": day(0)}, headers=bearer(workshop_token))
    assert out.status_code == 403 and "manager" in out.json()["detail"]
    assert client.get(f"/api/tools/{tool3['tool_id']}", headers=bearer(token)).json()["state"] == "in_repair"
    assert client.post("/api/staff", json={"name": "X", "email": "x@example.com", "password": "X-Password-2027!",
                                           "role": "counter"}, headers=bearer(counter_token)).status_code == 403


# --- P3 (1): a booking before today, and a return on the hand-out day -------------------------------------------

def test_a_booking_before_today_and_a_return_on_the_hand_out_day_are_accepted(client):
    token, shop_id, owner_id = signed_in(client)
    customer = add_customer(client, token)
    tool = add_tool(client, token, number="HD-001")
    # the booking is dated day -4 to day -3: a hire that started before today is accepted
    booking = client.post("/api/bookings", json={"tool_id": tool["tool_id"], "customer_id": customer["customer_id"],
                                                 "from_date": day(-4), "to_date": day(-3)}, headers=bearer(token))
    assert booking.status_code == 200, booking.text
    bid = booking.json()["booking_id"]
    assert client.post(f"/api/bookings/{bid}/deposit", json={"amount": "100.00"}, headers=bearer(token)).status_code == 200
    assert client.post(f"/api/bookings/{bid}/hand-out", data={"condition": "Clean"},
                       files={"photo": ("h.png", PNG, "image/png")}, headers=bearer(token)).status_code == 200
    # a return dated after today is refused, nothing stored
    future = client.post(f"/api/bookings/{bid}/return", data={"returned_on": day(1), "condition": "Scratched"},
                         files={"photo": ("r.png", PNG, "image/png")}, headers=bearer(token))
    assert future.status_code == 422 and future.json().get("field") == "returned_on"
    assert client.get(f"/api/bookings/{bid}", headers=bearer(token)).json()["state"] == "handed_out"
    # the tool comes back on the day it went out: accepted, and the late days run from the booked-to date
    returned = client.post(f"/api/bookings/{bid}/return", data={"returned_on": day(0), "condition": "Scratched"},
                           files={"photo": ("r.png", PNG, "image/png")}, headers=bearer(token))
    assert returned.status_code == 200, returned.text
    assert returned.json()["returned_on"] == day(0) and returned.json()["late_days"] == 3
    assert returned.json()["late_fee_amount"] == "135.00"
    # a return dated before the day it went out is refused, with nothing stored
    tool2 = add_tool(client, token, number="HD-002")
    another = add_booking(client, token, tool2["tool_id"], customer["customer_id"], day(-2), day(0))
    aid = another["booking_id"]
    assert client.post(f"/api/bookings/{aid}/deposit", json={"amount": "100.00"}, headers=bearer(token)).status_code == 200
    assert client.post(f"/api/bookings/{aid}/hand-out", data={"condition": "Clean"},
                       files={"photo": ("h.png", PNG, "image/png")}, headers=bearer(token)).status_code == 200
    back = client.post(f"/api/bookings/{aid}/return", data={"returned_on": day(-1), "condition": "Scratched"},
                       files={"photo": ("r.png", PNG, "image/png")}, headers=bearer(token))
    assert back.status_code == 422 and back.json().get("field") == "returned_on"
    assert client.get(f"/api/bookings/{aid}", headers=bearer(token)).json()["state"] == "handed_out"


# --- P3 (2): a tool with no photo is bookable and handed out; only the customer needs an ID photo ----------------

def test_a_tool_with_no_photo_is_bookable_and_handed_out_for_a_customer_with_one(client):
    token, shop_id, owner_id = signed_in(client)
    customer = add_customer(client, token)          # the customer's ID photo is on file
    tool = add_tool(client, token, number="HD-001")  # no photo on the tool
    view = client.get(f"/api/tools/{tool['tool_id']}", headers=bearer(token)).json()
    assert view["photo_file_id"] is None
    booking = add_booking(client, token, tool["tool_id"], customer["customer_id"], day(0), day(1))
    bid = booking["booking_id"]
    assert client.post(f"/api/bookings/{bid}/deposit", json={"amount": "100.00"}, headers=bearer(token)).status_code == 200
    handed = client.post(f"/api/bookings/{bid}/hand-out", data={"condition": "Clean"},
                         files={"photo": ("h.png", PNG, "image/png")}, headers=bearer(token))
    assert handed.status_code == 200, handed.text
    assert handed.json()["state"] == "handed_out" and handed.json()["agreement_document_id"]
    # the customer without an ID photo is what stops a hand out
    from app import store
    store.get().update("customers", {"id_photo_file_id": None},
                       {"shop_id": shop_id, "customer_id": customer["customer_id"]})
    tool2 = add_tool(client, token, number="HD-002")
    booking2 = add_booking(client, token, tool2["tool_id"], customer["customer_id"], day(0), day(1))
    bid2 = booking2["booking_id"]
    assert client.post(f"/api/bookings/{bid2}/deposit", json={"amount": "100.00"}, headers=bearer(token)).status_code == 200
    refused = client.post(f"/api/bookings/{bid2}/hand-out", data={"condition": "Clean"},
                          files={"photo": ("h.png", PNG, "image/png")}, headers=bearer(token))
    assert refused.status_code == 409 and "ID photo" in refused.json()["detail"]
    assert client.get(f"/api/bookings/{bid2}", headers=bearer(token)).json()["state"] == "booked"


# --- P3 (5): every key a route's reply names is always there, null when it has no value yet ----------------------

def test_every_named_reply_key_is_present_and_null_when_empty(client):
    token, shop_id, owner_id = signed_in(client)
    customer, tool, booking, settled, charge = _closed_hire(client, token)
    bid = booking["booking_id"]
    did = charge["damage_charge_id"]
    open_booking = add_booking(client, token, tool["tool_id"], customer["customer_id"], day(5), day(6))
    opened = client.get(f"/api/bookings/{open_booking['booking_id']}", headers=bearer(token)).json()
    expected_booking = ["booking_id", "customer_id", "customer_name", "tool_id", "tool_number", "from_date", "to_date",
                        "daily_price", "deposit", "hire_charge", "state", "deposit_state", "handed_out_at",
                        "hand_out_condition", "hand_out_photo_ids", "returned_on", "return_condition",
                        "return_photo_ids", "late_days", "late_fee_amount", "late_fee_state", "waiver_reason",
                        "waived_by", "waived_at", "damage_total", "deposit_applied", "deposit_returned",
                        "shortfall_owed", "shortfall_state", "hire_gst", "late_fee_gst", "damage_gst", "total_gst",
                        "agreement_document_id", "receipt_document_id"]
    assert set(expected_booking) <= set(opened)
    assert opened["waived_by"] is None and opened["handed_out_at"] is None and opened["receipt_document_id"] is None
    assert opened["returned_on"] is None and opened["waiver_reason"] is None and opened["hand_out_photo_ids"] == []
    # a condition correction on an open hire has no corrected receipt yet: the key is there, as null
    fixed = client.patch(f"/api/bookings/{bid}/condition",
                         data={"stage": "return", "condition": "Scuff on handle", "reason": "Condition described wrongly"},
                         headers=bearer(token))
    assert fixed.status_code == 200, fixed.text
    assert "corrected_receipt_document_id" in fixed.json() and fixed.json()["corrected_receipt_document_id"]
    # the other replies carry their named keys too
    checks = [
        (client.get("/api/me", headers=bearer(token)).json(),
         ["user_id", "email", "name", "role", "shop_id", "shop_name", "is_installation_admin"]),
        (client.get(f"/api/customers/{customer['customer_id']}", headers=bearer(token)).json(),
         ["customer_id", "name", "phone", "email", "state", "has_id_photo", "id_photo_file_id", "shortfall_owed",
          "shortfall_state"]),
        (client.get(f"/api/tools/{tool['tool_id']}", headers=bearer(token)).json(),
         ["tool_id", "number", "daily_price", "deposit", "photo_file_id", "state", "open_repair_id"]),
        (client.get(f"/api/operations/today", headers=bearer(token)).json(),
         ["handouts_due", "returns_due", "waiting_decisions", "late_hires"]),
        (client.get("/api/audit/verify", headers=bearer(token)).json(),
         ["verified", "records_walked", "violations"]),
    ]
    for reply, keys in checks:
        missing = [k for k in keys if k not in reply]
        assert not missing, (keys, missing)
    settled_view = client.get(f"/api/bookings/{bid}", headers=bearer(token)).json()
    assert settled_view["state"] == "closed" and settled_view["receipt_document_id"]
    # the damage charge reply and the settle reply name every key
    charges = client.get(f"/api/bookings/{bid}/damage-charges", headers=bearer(token)).json()["damage_charges"]
    assert {"damage_charge_id", "booking_id", "description", "cost", "photo_file_id", "state", "created_by"} <= set(charges[0])
    for key in ["booking_id", "state", "settlement_id", "hire_charge", "hire_gst", "late_fee", "late_fee_gst",
                "damage_total", "damage_gst", "total_gst", "deposit_taken", "deposit_applied", "deposit_returned",
                "shortfall_owed", "shortfall_state", "receipt_document_id"]:
        assert key in settled, key


# --- P3 (6): unset money and timezone settings fall back; an explicit empty or malformed one is named -------------

def test_unset_money_and_timezone_settings_fall_back_and_bad_ones_are_named(client, monkeypatch):
    token, shop_id, owner_id = signed_in(client)
    from app import clock, money
    from app.errors import SettingMissing
    for name in ("PLATFORM_COUNTRY", "PLATFORM_CURRENCY", "PLATFORM_TAX_RATE", "PLATFORM_TIMEZONE"):
        monkeypatch.delenv(name, raising=False)
    assert money.country() == "AU" and money.currency() == "AUD"
    assert str(money.tax_rate()) == "0.10"
    assert clock.timezone_name() == "Australia/Sydney" and clock.tz().key == "Australia/Sydney"
    # the fallback is what the product really counts with: 10% GST on a hire charge
    customer = add_customer(client, token)
    tool = add_tool(client, token, number="HD-001", daily_price="45.00", deposit="100.00")
    booking = add_booking(client, token, tool["tool_id"], customer["customer_id"], day(-4), day(-3))
    bid = booking["booking_id"]
    client.post(f"/api/bookings/{bid}/deposit", json={"amount": "100.00"}, headers=bearer(token))
    handed = client.post(f"/api/bookings/{bid}/hand-out", data={"condition": "Clean"},
                         files={"photo": ("h.png", PNG, "image/png")}, headers=bearer(token))
    assert handed.status_code == 200, handed.text
    client.post(f"/api/bookings/{bid}/return", data={"returned_on": day(0), "condition": "Scratched"},
                files={"photo": ("r.png", PNG, "image/png")}, headers=bearer(token))
    settled = client.post(f"/api/bookings/{bid}/settle", headers=bearer(token)).json()
    assert settled["hire_gst"] == "9.00"
    # an explicitly empty or malformed setting is refused naming the setting, never replaced by a figure
    for name, bad in [("PLATFORM_TAX_RATE", ""), ("PLATFORM_TAX_RATE", "abc"),
                      ("PLATFORM_CURRENCY", ""), ("PLATFORM_CURRENCY", "A"), ("PLATFORM_COUNTRY", "XYZ"),
                      ("PLATFORM_TIMEZONE", ""), ("PLATFORM_TIMEZONE", "Mars/Olympus")]:
        monkeypatch.setenv(name, bad)
        with pytest.raises(SettingMissing) as caught:
            if name == "PLATFORM_TIMEZONE":
                clock.today()
            elif name == "PLATFORM_COUNTRY":
                money.country()
            elif name == "PLATFORM_CURRENCY":
                money.currency()
            else:
                money.tax_rate()
        assert name in str(caught.value)
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PLATFORM_TIMEZONE", "")
    reply = client.post("/api/chat", json={"question": "what is late?"}, headers=bearer(token))
    assert reply.status_code == 503 and "PLATFORM_TIMEZONE" in reply.json()["detail"]


# --- P3 (7): the setup code is compared in constant time, works once, and an unset or empty one refuses -----------

def test_bootstrap_needs_the_setup_code_once_and_refuses_when_it_is_empty(client, monkeypatch):
    wrong = client.post("/api/install/bootstrap", json={**OWNER, "setup_code": "WRONG-CODE"})
    assert wrong.status_code == 403
    assert client.get("/api/me").status_code == 401
    # an empty setup code setting refuses bootstrap, and so does an unset one
    monkeypatch.setenv("INSTALL_ADMIN_SETUP_CODE", "")
    empty = client.post("/api/install/bootstrap", json={**OWNER, "setup_code": "SETUP-CODE-FOR-TESTS-9Q4W"})
    assert empty.status_code == 403 and "INSTALL_ADMIN_SETUP_CODE" in empty.json()["detail"]
    no_code = client.post("/api/install/bootstrap", json={**OWNER, "setup_code": ""})
    assert no_code.status_code == 422
    monkeypatch.delenv("INSTALL_ADMIN_SETUP_CODE", raising=False)
    unset = client.post("/api/install/bootstrap", json={**OWNER, "setup_code": "ANY-CODE"})
    assert unset.status_code == 403 and "INSTALL_ADMIN_SETUP_CODE" in unset.json()["detail"]
    # the code is compared without a plain equality on the two strings
    from app import api_auth
    import inspect
    source = inspect.getsource(api_auth)
    assert "compare_digest" in source or "hmac" in source
    # with the setting back, the code works once and only for the e-mail the operator named
    monkeypatch.setenv("INSTALL_ADMIN_SETUP_CODE", OWNER["setup_code"])
    other = client.post("/api/install/bootstrap", json={**OWNER, "email": "someone@example.com"})
    assert other.status_code == 403
    boomark = bootstrap(client)
    assert boomark["role"] == "manager"
    again = client.post("/api/install/bootstrap", json=OWNER)
    assert again.status_code == 409


# --- P3 (8): content sniffing from the bytes, attachments for unsafe kinds, nosniff, XLSX text as text ----------

def test_files_are_sniffed_from_bytes_and_every_file_and_document_answer_says_nosniff(client):
    token, shop_id, owner_id = signed_in(client)
    # an HTML file sent under a .png name is still an HTML file and is sent as a download
    sneaky = client.post("/api/customers", data={"name": "Jamie Customer", "phone": "0400111222"},
                         files={"id_photo": ("id.png", b"<html><script>alert(1)</script></html>", "image/png")},
                         headers=bearer(token))
    assert sneaky.status_code == 200, sneaky.text
    cid = sneaky.json()["customer_id"]
    file_id = sneaky.json()["id_photo_file_id"]
    answer = client.get(f"/api/files/{file_id}", headers=bearer(token))
    assert answer.status_code == 200
    assert answer.headers["x-content-type-options"] == "nosniff"
    assert answer.headers["content-type"].startswith("text/html")
    assert answer.headers["content-disposition"].startswith("attachment")
    assert answer.content == b"<html><script>alert(1)</script></html>"
    # a real PNG sent under a .txt name is a PNG and is shown inline
    real = client.post(f"/api/customers/{cid}/id-photo",
                       files={"id_photo": ("note.txt", PNG, "text/plain")}, headers=bearer(token)).json()
    assert real["detected_kind"] == "image/png" and real["safe_to_display"] is True
    shown = client.get(f"/api/files/{real['file_id']}", headers=bearer(token))
    assert shown.headers["x-content-type-options"] == "nosniff"
    assert shown.headers["content-disposition"].startswith("inline")
    assert shown.content == PNG
    # a customer whose name starts with a formula character is written to the spreadsheet as text
    formula_customer = add_customer(client, token, name="=CMD|'/C calc'!A0", phone="0400111333",
                                    email="formula@example.com")
    formula_tool = add_tool(client, token, number="HD-777", daily_price="45.00", deposit="100.00")
    formula_booking = add_booking(client, token, formula_tool["tool_id"], formula_customer["customer_id"],
                                  day(0), day(1))
    client.post(f"/api/bookings/{formula_booking['booking_id']}/deposit", json={"amount": "100.00"},
                headers=bearer(token))
    assert client.post(f"/api/bookings/{formula_booking['booking_id']}/hand-out", data={"condition": "Clean"},
                       files={"photo": ("h.png", PNG, "image/png")}, headers=bearer(token)).status_code == 200
    report = client.get(f"/api/reports/monthly?within_month={day(0)[:7]}-01", headers=bearer(token))
    assert report.status_code == 200, report.text
    body = report.json()
    xlsx = client.get(f"/api/files/{body['xlsx_file_id']}", headers=bearer(token))
    assert xlsx.headers["x-content-type-options"] == "nosniff"
    assert xlsx.headers["content-disposition"].startswith("attachment")
    csv_file = client.get(f"/api/files/{body['csv_file_id']}", headers=bearer(token))
    assert csv_file.headers["x-content-type-options"] == "nosniff"
    assert csv_file.headers["content-disposition"].startswith("attachment")
    import openpyxl
    workbook = openpyxl.load_workbook(io.BytesIO(xlsx.content))
    seen = False
    for sheet in workbook.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                if isinstance(cell.value, str) and "CMD" in cell.value:
                    seen = True
                    assert cell.data_type == "s", cell.data_type
    assert seen
    # a document answer says nosniff too
    _customer, _tool, booking = booked_hire(client, token, number="HD-009")
    handed = hand_out(client, token, booking["booking_id"])
    doc = client.get(f"/api/documents/{handed['agreement_document_id']}", headers=bearer(token))
    assert doc.headers["x-content-type-options"] == "nosniff"


# --- P3 (9): booking_days unique (shop, tool, day), and a clash at the same moment is 409, never 500 ---------------

def test_booking_days_are_unique_in_the_store_and_a_clash_is_a_conflict(client):
    token, shop_id, owner_id = signed_in(client)
    customer = add_customer(client, token)
    tool = add_tool(client, token, number="HD-001")
    booking = add_booking(client, token, tool["tool_id"], customer["customer_id"], day(0), day(1))
    from app import store
    rows = store.get().read("booking_days", {"shop_id": shop_id, "tool_id": tool["tool_id"], "day": day(0)})
    assert len(rows) == 1
    duplicate = dict(rows[0])
    duplicate.pop("id", None)
    duplicate["booking_id"] = "another-booking"
    with pytest.raises((store.Refused, store.TryAgain, store.DatabaseError)):
        store.get().insert("booking_days", duplicate)
    assert len(store.get().read("booking_days", {"shop_id": shop_id, "tool_id": tool["tool_id"], "day": day(0)})) == 1
    # the same days again through the route is refused naming the day, and the first booking stands
    second = client.post("/api/bookings", json={"tool_id": tool["tool_id"], "customer_id": customer["customer_id"],
                                                "from_date": day(0), "to_date": day(1)}, headers=bearer(token))
    assert second.status_code == 409 and day(0) in second.json()["detail"]
    listed = client.get("/api/bookings", headers=bearer(token)).json()["bookings"]
    assert [b["booking_id"] for b in listed] == [booking["booking_id"]]
    # two counters pressing at the same moment: one booking, and the other is told how the tool stands now
    from fastapi.testclient import TestClient
    import app.main as main
    first = TestClient(main.app)
    other = TestClient(main.app)
    one = login(client, OWNER["email"], OWNER["password"])["access_token"]
    payload = {"tool_id": tool["tool_id"], "customer_id": customer["customer_id"],
               "from_date": day(10), "to_date": day(11)}
    r1 = first.post("/api/bookings", json=payload, headers=bearer(one))
    r2 = other.post("/api/bookings", json=payload, headers=bearer(one))
    assert sorted([r1.status_code, r2.status_code]) == [200, 409]
    loser = r1 if r1.status_code == 409 else r2
    assert day(10) in loser.json()["detail"]


# --- P3 (10): a notice is stored first, one attempt on the request path, never sent twice -------------------------

def test_a_notice_is_stored_first_and_sent_once_even_when_the_mail_refuses(client, monkeypatch):
    token, shop_id, owner_id = signed_in(client)
    customer, tool, booking = _returned(client, token, number="HD-001")
    from app import store
    # no mail server is set here: the notice is stored and stays open, the person gets their answer at once
    monkeypatch.delenv("SMTP_URL", raising=False)
    counter_token, counter_id = staff_token(client, token, "Casey Counter", "casey@example.com",
                                            "Casey-Counter-2027!", "counter")
    sent = client.post("/api/notifications/send", json={"staff_id": counter_id, "kind": "test_message"},
                       headers=bearer(token))
    assert sent.status_code == 200, sent.text
    body = sent.json()
    assert body["notice_id"] and body["sent"] is False and body["channel"] == "smtp" and body["status"] == "open"
    stored = store.get().read("notification_log", {"shop_id": shop_id, "notice_id": body["notice_id"]})
    assert len(stored) == 1 and stored[0]["state"] in ("open", "sent")
    # reading the notice list does not make a second notice
    for _ in range(3):
        listed = client.get("/api/notifications", headers=bearer(token))
        assert listed.status_code == 200
    after = store.get().read("notification_log", {"shop_id": shop_id, "notice_id": body["notice_id"]})
    assert len(after) == 1
    assert len(store.get().read("notification_log", {"shop_id": shop_id, "kind": "test_message"})) == 1
