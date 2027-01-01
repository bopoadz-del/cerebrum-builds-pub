"""Amendments on open hires, corrections on closed hires, and the hash-chained audit trail of the shop."""

from __future__ import annotations

from conftest import add_booking, add_customer, add_tool, bearer, booked_hire, day, hand_out, return_tool, signed_in, staff_token

PNG = b"\x89PNG\r\n\x1a\nphoto"


def _closed_hire(client, token, number="HD-001", price="45.00", deposit="100.00", damage="80.00"):
    customer, tool, booking = booked_hire(client, token, number=number, price=price, deposit=deposit,
                                          from_offset=-4, to_offset=-3)
    bid = booking["booking_id"]
    hand_out(client, token, bid)
    return_tool(client, token, bid, day(0))
    workshop_token, _ = staff_token(client, token, "Wendy Workshop", "wendy@example.com", "Wendy-Workshop-2027!", "workshop")
    charge = client.post(f"/api/bookings/{bid}/damage-charges", data={"description": "Cracked housing", "cost": damage},
                         files={"photo": ("d.png", PNG, "image/png")}, headers=bearer(workshop_token)).json()
    approved = client.post(f"/api/damage-charges/{charge['damage_charge_id']}/approve", json={"approved_cost": damage},
                           headers=bearer(token))
    assert approved.status_code == 200, approved.text
    settled = client.post(f"/api/bookings/{bid}/settle", headers=bearer(token))
    assert settled.status_code == 200, settled.text
    settled = settled.json()
    return customer, tool, booking, settled


def test_closed_hire_correction_of_daily_price_recomputes_everything(client):
    token, shop_id, owner_id = signed_in(client)
    customer, tool, booking, settled = _closed_hire(client, token)
    bid = booking["booking_id"]
    assert settled["hire_charge"] == "90.00" and settled["late_fee"] == "135.00"
    assert settled["shortfall_owed"] == "115.00"
    old_receipt = settled["receipt_document_id"]
    # a stale old value is refused
    stale = client.post(f"/api/bookings/{bid}/corrections",
                        json={"field_name": "daily_price", "old_value": "50.00", "new_value": "40.00",
                              "reason": "Daily price entered wrong"}, headers=bearer(token))
    assert stale.status_code == 409
    corrected = client.post(f"/api/bookings/{bid}/corrections",
                            json={"field_name": "daily_price", "old_value": "45.00", "new_value": "40.00",
                                  "reason": "Daily price entered wrong"}, headers=bearer(token))
    assert corrected.status_code == 200, corrected.text
    body = corrected.json()
    assert body["old_value"] == "45.00" and body["new_value"] == "40.00"
    assert body["corrected_by"] == owner_id and body["corrected_receipt_document_id"]
    view = client.get(f"/api/bookings/{bid}", headers=bearer(token)).json()
    # hire charge 80.00, late fee 120.00, damage 80.00: 200.00 of charges against the 100.00 deposit, so 100.00
    # is taken from the deposit and 100.00 stands owed; the GST 8.00 + 12.00 + 8.00 is its own line, held apart
    assert view["hire_charge"] == "80.00" and view["late_fee_amount"] == "120.00"
    assert view["hire_gst"] == "8.00" and view["late_fee_gst"] == "12.00" and view["damage_gst"] == "8.00"
    assert view["total_gst"] == "28.00"
    assert view["deposit_applied"] == "100.00" and view["shortfall_owed"] == "100.00"
    assert view["state"] == "closed" and view["receipt_document_id"] == body["corrected_receipt_document_id"]
    # the old value is kept beside the new one, with who, when and why
    listed = client.get(f"/api/bookings/{bid}/corrections", headers=bearer(token)).json()["corrections"]
    row = next(r for r in listed if r["field_name"] == "daily_price")
    assert row["old_value"] == "45.00" and row["new_value"] == "40.00" and row["reason"] == "Daily price entered wrong"
    # only the last version of the receipt counts
    from app import store
    docs = store.get().read("documents", {"shop_id": shop_id, "booking_id": bid}, order="id")
    flags = {d["document_id"]: d["superseded"] for d in docs}
    assert flags[old_receipt] is True and flags[body["corrected_receipt_document_id"]] is False
    # the customer was told
    notices = store.get().read("notification_log", {"shop_id": shop_id}, order="-id")
    assert any(n["kind"] == "corrected_document" and n["recipient"] == "hd-001@example.com" for n in notices)


def test_a_date_correction_on_a_closed_hire_rechecks_days_and_late_fee(client):
    token, shop_id, owner_id = signed_in(client)
    customer, tool, booking, settled = _closed_hire(client, token, number="HD-001")
    bid = booking["booking_id"]
    assert settled["late_fee"] == "135.00"
    # moving the booked-to date one day later makes it two late days instead of three
    moved = client.post(f"/api/bookings/{bid}/corrections",
                        json={"field_name": "to_date", "old_value": day(-3), "new_value": day(-2),
                              "reason": "Booked to date was written a day early"}, headers=bearer(token))
    assert moved.status_code == 200, moved.text
    view = client.get(f"/api/bookings/{bid}", headers=bearer(token)).json()
    assert view["to_date"] == day(-2) and view["late_days"] == 2 and view["late_fee_amount"] == "90.00"
    assert view["state"] == "closed"
    # another hire of the same tool takes day 5; a correction of the booked-to date onto it is refused naming the day
    other = add_customer(client, token, name="Other Customer", phone="0400999888", email="other@example.com")
    add_booking(client, token, tool["tool_id"], other["customer_id"], day(5), day(5))
    clash = client.post(f"/api/bookings/{bid}/corrections",
                        json={"field_name": "to_date", "old_value": day(-2), "new_value": day(5),
                              "reason": "no clash allowed"}, headers=bearer(token))
    assert clash.status_code == 409 and day(5) in clash.json()["detail"]
    # the late fee is untouched by the refused correction
    assert client.get(f"/api/bookings/{bid}", headers=bearer(token)).json()["late_fee_amount"] == "90.00"


def test_a_correction_is_refused_on_an_open_hire_and_amend_is_refused_on_a_closed_one(client):
    token, shop_id, owner_id = signed_in(client)
    customer, tool, booking = booked_hire(client, token, number="HD-001")
    bid = booking["booking_id"]
    open_correction = client.post(f"/api/bookings/{bid}/corrections",
                                  json={"field_name": "daily_price", "old_value": "45.00", "new_value": "40.00",
                                        "reason": "x"}, headers=bearer(token))
    assert open_correction.status_code == 409
    cancelled = dict(booking)
    client.post(f"/api/bookings/{bid}/cancel", headers=bearer(token))
    closed_amend = client.post(f"/api/bookings/{bid}/amend",
                               json={"from_date": day(0), "to_date": day(2), "reason": "extend"}, headers=bearer(token))
    assert closed_amend.status_code == 409


def test_amend_on_an_open_hire_recomputes_the_charge_and_keeps_the_old_values(client):
    token, shop_id, owner_id = signed_in(client)
    counter_token, _ = staff_token(client, token, "Casey Counter", "casey@example.com", "Casey-Counter-2027!", "counter")
    customer, tool, booking = booked_hire(client, token, number="HD-001", price="45.00", deposit="100.00")
    bid = booking["booking_id"]
    assert booking["hire_charge"] == "90.00"
    amended = client.post(f"/api/bookings/{bid}/amend",
                          json={"from_date": day(0), "to_date": day(2), "reason": "Customer extended by one day"},
                          headers=bearer(counter_token))
    assert amended.status_code == 200, amended.text
    body = amended.json()
    assert body["to_date"] == day(2) and body["hire_charge"] == "135.00" and body["correction_id"]
    # the day rows were rewritten: a second booking for day 2 is refused, and day 1 stays held
    other = add_customer(client, token, name="Other Customer", phone="0400999888", email="other@example.com")
    clash = client.post("/api/bookings", json={"tool_id": tool["tool_id"], "customer_id": other["customer_id"],
                                               "from_date": day(2), "to_date": day(2)}, headers=bearer(token))
    assert clash.status_code == 409 and day(2) in clash.json()["detail"]
    corrections = client.get(f"/api/bookings/{bid}/corrections", headers=bearer(counter_token)).json()["corrections"]
    fields = {(c["field_name"], c["old_value"], c["new_value"]) for c in corrections}
    assert ("to_date", day(1), day(2)) in fields
    assert all(c["reason"] == "Customer extended by one day" for c in corrections)


def test_condition_correction_on_a_closed_hire_keeps_the_old_photo_and_issues_a_corrected_receipt(client):
    token, shop_id, owner_id = signed_in(client)
    customer, tool, booking, settled = _closed_hire(client, token)
    bid = booking["booking_id"]
    before = client.get(f"/api/bookings/{bid}", headers=bearer(token)).json()
    old_photo = before["return_photo_ids"][0]
    fixed = client.patch(f"/api/bookings/{bid}/condition", data={"stage": "return", "condition": "Scuff on handle noted at return",
                                                                 "reason": "Condition described wrongly"},
                         files={"photo": ("return-corrected.png", PNG + b"2", "image/png")}, headers=bearer(token))
    assert fixed.status_code == 200, fixed.text
    body = fixed.json()
    assert body["old_photo_file_id"] == old_photo and body["photo_file_id"] != old_photo
    assert body["corrected_receipt_document_id"]
    view = client.get(f"/api/bookings/{bid}", headers=bearer(token)).json()
    assert view["return_condition"] == "Scuff on handle noted at return"
    assert view["state"] == "closed"
    # both originals are kept
    assert client.get(f"/api/files/{old_photo}", headers=bearer(token)).status_code == 200
    assert client.get(f"/api/files/{body['photo_file_id']}", headers=bearer(token)).status_code == 200
    listed = client.get(f"/api/bookings/{bid}/corrections", headers=bearer(token)).json()["corrections"]
    assert any(c["field_name"] == "return_condition" and c["old_file_id"] == old_photo for c in listed)


def test_audit_trail_is_a_chain_of_the_shop_and_another_shop_has_its_own(client):
    token, shop_id, owner_id = signed_in(client)
    customer, tool, booking = booked_hire(client, token, number="HD-001")
    listed = client.get("/api/audit", headers=bearer(token))
    assert listed.status_code == 200
    actions = [e["action"] for e in listed.json()["events"]]
    assert "shop.opened" in actions and "booking.created" in actions and "deposit.taken" in actions
    verified = client.get("/api/audit/verify", headers=bearer(token)).json()
    assert verified["verified"] is True and verified["records_walked"] == listed.json()["total"]
    # a second shop has its own chain, and sees none of the first shop's entries
    second = client.post("/api/shops", json={"name": "Second Shop"}, headers=bearer(token)).json()
    fresh = client.get("/api/audit", headers=bearer(token)).json()
    assert fresh["total"] < listed.json()["total"] + 2
    assert all(e["tenant_id"] == second["shop_id"] for e in fresh["events"])
    # a counter staff member may not read the chain
    counter_token, _ = staff_token(client, token, "Casey Counter", "casey@example.com", "Casey-Counter-2027!", "counter")
    assert client.get("/api/audit", headers=bearer(token)).status_code == 200
    back = client.post("/api/shops/select", json={"shop_id": shop_id}, headers=bearer(token))
    assert back.status_code == 200
    assert client.get("/api/audit", headers=bearer(counter_token)).status_code == 403
