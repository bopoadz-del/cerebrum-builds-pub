"""Damage found on a returned tool: written by workshop staff, approved only by the manager who did not write it."""

from __future__ import annotations

from conftest import bearer, booked_hire, day, hand_out, return_tool, signed_in, staff_token

PNG = b"\x89PNG\r\n\x1a\ndamage-photo"


def _returned_hire(client, token, number="HD-001", price="45.00", deposit="100.00"):
    customer, tool, booking = booked_hire(client, token, number=number, price=price, deposit=deposit,
                                          from_offset=-1, to_offset=-1)
    hand_out(client, token, booking["booking_id"])
    return_tool(client, token, booking["booking_id"], day(0))
    return customer, tool, booking


def _write(client, token, booking_id, cost="80.00", description="Cracked housing"):
    return client.post(f"/api/bookings/{booking_id}/damage-charges",
                       data={"description": description, "cost": cost},
                       files={"photo": ("damage.png", PNG, "image/png")}, headers=bearer(token))


def test_damage_is_written_after_return_with_photo_cost_and_writer(client):
    token, shop_id, owner_id = signed_in(client)
    workshop_token, workshop_id = staff_token(client, token, "Wendy Workshop", "wendy@example.com",
                                              "Wendy-Workshop-2027!", "workshop")
    customer, tool, booking = booked_hire(client, token, number="HD-001")
    bid = booking["booking_id"]
    too_early = _write(client, workshop_token, bid)
    assert too_early.status_code == 409 and "returned" in too_early.json()["detail"]
    hand_out(client, token, bid)
    after_return = _write(client, workshop_token, bid)
    assert after_return.status_code == 409
    return_tool(client, token, bid, day(0))
    no_photo = client.post(f"/api/bookings/{bid}/damage-charges", data={"description": "Crack", "cost": "80.00"},
                           headers=bearer(workshop_token))
    assert no_photo.status_code == 422 and no_photo.json().get("field") == "photo"
    written = _write(client, workshop_token, bid)
    assert written.status_code == 200
    body = written.json()
    assert body["state"] == "pending_approval" and body["cost"] == "80.00"
    assert body["created_by"] == workshop_id and body["photo_file_id"]
    listed = client.get(f"/api/bookings/{bid}/damage-charges", headers=bearer(token)).json()["damage_charges"]
    assert len(listed) == 1 and listed[0]["damage_charge_id"] == body["damage_charge_id"]


def test_writer_cannot_approve_and_a_pending_charge_blocks_settlement(client):
    token, shop_id, owner_id = signed_in(client)
    workshop_token, _ = staff_token(client, token, "Wendy Workshop", "wendy@example.com", "Wendy-Workshop-2027!", "workshop")
    counter_token, _ = staff_token(client, token, "Casey Counter", "casey@example.com", "Casey-Counter-2027!", "counter")
    customer, tool, booking = _returned_hire(client, token)
    bid = booking["booking_id"]
    charge = _write(client, workshop_token, bid).json()
    did = charge["damage_charge_id"]
    # the writer may not approve, and counter staff may not approve
    assert client.post(f"/api/damage-charges/{did}/approve", json={"approved_cost": "80.00"},
                       headers=bearer(workshop_token)).status_code == 403
    assert client.post(f"/api/damage-charges/{did}/approve", json={"approved_cost": "80.00"},
                       headers=bearer(counter_token)).status_code == 403
    # settlement waits while the charge is pending
    blocked = client.post(f"/api/bookings/{bid}/settle", headers=bearer(counter_token))
    assert blocked.status_code == 409 and did in blocked.json()["detail"]
    # the manager approves only the current cost
    stale = client.post(f"/api/damage-charges/{did}/approve", json={"approved_cost": "75.00"}, headers=bearer(token))
    assert stale.status_code == 409
    approved = client.post(f"/api/damage-charges/{did}/approve", json={"approved_cost": "80.00"}, headers=bearer(token))
    assert approved.status_code == 200 and approved.json()["state"] == "approved"
    settled = client.post(f"/api/bookings/{bid}/settle", headers=bearer(counter_token))
    assert settled.status_code == 200 and settled.json()["damage_total"] == "80.00"
    assert settled.json()["damage_gst"] == "8.00"


def test_manager_who_wrote_a_charge_cannot_approve_it_even_as_sole_manager(client):
    token, shop_id, owner_id = signed_in(client)
    customer, tool, booking = _returned_hire(client, token)
    bid = booking["booking_id"]
    charge = _write(client, token, bid).json()   # the manager is the writer
    did = charge["damage_charge_id"]
    refused = client.post(f"/api/damage-charges/{did}/approve", json={"approved_cost": "80.00"}, headers=bearer(token))
    assert refused.status_code == 403 and "wrote" in refused.json()["detail"]


def test_rejected_charge_must_be_rewritten_and_decided_before_settlement(client):
    token, shop_id, owner_id = signed_in(client)
    workshop_token, _ = staff_token(client, token, "Wendy Workshop", "wendy@example.com", "Wendy-Workshop-2027!", "workshop")
    customer, tool, booking = _returned_hire(client, token)
    bid = booking["booking_id"]
    charge = _write(client, workshop_token, bid).json()
    did = charge["damage_charge_id"]
    rejected = client.post(f"/api/damage-charges/{did}/reject", json={"reason": "Not caused by hire"}, headers=bearer(token))
    assert rejected.status_code == 200 and rejected.json()["state"] == "rejected"
    assert client.post(f"/api/bookings/{bid}/settle", headers=bearer(token)).status_code == 409
    # workshop staff rewrite it: it goes back to pending approval
    revised = client.post(f"/api/damage-charges/{did}/revise",
                          data={"description": "Cracked housing, revised", "cost": "85.00"},
                          files={"photo": ("damage2.png", PNG + b"2", "image/png")}, headers=bearer(workshop_token))
    assert revised.status_code == 200 and revised.json()["state"] == "pending_approval"
    approved = client.post(f"/api/damage-charges/{did}/approve", json={"approved_cost": "85.00"}, headers=bearer(token))
    assert approved.status_code == 200 and approved.json()["state"] == "approved"
    assert client.post(f"/api/bookings/{bid}/settle", headers=bearer(token)).status_code == 200


def test_withdrawn_charge_is_never_charged_and_does_not_block_settlement(client):
    token, shop_id, owner_id = signed_in(client)
    workshop_token, _ = staff_token(client, token, "Wendy Workshop", "wendy@example.com", "Wendy-Workshop-2027!", "workshop")
    customer, tool, booking = _returned_hire(client, token, price="45.00", deposit="100.00")
    bid = booking["booking_id"]
    charge = _write(client, workshop_token, bid).json()
    did = charge["damage_charge_id"]
    withdrawn = client.post(f"/api/damage-charges/{did}/withdraw", json={"reason": "Duplicate entry"}, headers=bearer(token))
    assert withdrawn.status_code == 200 and withdrawn.json()["state"] == "withdrawn"
    settled = client.post(f"/api/bookings/{bid}/settle", headers=bearer(token)).json()
    assert settled["damage_total"] == "0.00"
    # a withdrawn charge is kept and not deleted
    listed = client.get(f"/api/bookings/{bid}/damage-charges", headers=bearer(token)).json()["damage_charges"]
    assert any(c["damage_charge_id"] == did and c["state"] == "withdrawn" for c in listed)
    # revising a withdrawn charge is refused
    assert client.post(f"/api/damage-charges/{did}/revise",
                       data={"description": "again", "cost": "10.00"},
                       files={"photo": ("d.png", PNG, "image/png")}, headers=bearer(workshop_token)).status_code == 409


def test_changed_cost_clears_the_approval_until_the_manager_approves_the_new_cost(client):
    token, shop_id, owner_id = signed_in(client)
    workshop_token, _ = staff_token(client, token, "Wendy Workshop", "wendy@example.com", "Wendy-Workshop-2027!", "workshop")
    customer, tool, booking = _returned_hire(client, token, price="45.00", deposit="100.00")
    bid = booking["booking_id"]
    charge = _write(client, workshop_token, bid).json()
    did = charge["damage_charge_id"]
    client.post(f"/api/damage-charges/{did}/approve", json={"approved_cost": "80.00"}, headers=bearer(token))
    # workshop staff correct the cost: the approval no longer holds
    stale = client.post(f"/api/damage-charges/{did}/correct-cost",
                        json={"old_cost": "70.00", "new_cost": "82.00", "reason": "Cost entered wrong"}, headers=bearer(workshop_token))
    assert stale.status_code == 409
    fixed = client.post(f"/api/damage-charges/{did}/correct-cost",
                        json={"old_cost": "80.00", "new_cost": "82.00", "reason": "Cost entered wrong"}, headers=bearer(workshop_token))
    assert fixed.status_code == 200
    body = fixed.json()
    assert body["state"] == "reapproval_required" and body["requires_new_approval"] is True
    # settlement waits for the new approval
    assert client.post(f"/api/bookings/{bid}/settle", headers=bearer(token)).status_code == 409
    again = client.post(f"/api/damage-charges/{did}/approve", json={"approved_cost": "82.00"}, headers=bearer(token))
    assert again.status_code == 200 and again.json()["state"] == "approved"
    settled = client.post(f"/api/bookings/{bid}/settle", headers=bearer(token)).json()
    assert settled["damage_total"] == "82.00"
    # the old and the new cost are both kept in the corrections
    from app import store
    rows = store.get().read("corrections", {"shop_id": shop_id, "entity_id": did})
    assert any(r["field_name"] == "cost" and r["old_value"] == "80.00" and r["new_value"] == "82.00" for r in rows)


def test_cost_changed_on_a_charged_hire_keeps_it_closed_until_a_new_approval(client):
    token, shop_id, owner_id = signed_in(client)
    workshop_token, _ = staff_token(client, token, "Wendy Workshop", "wendy@example.com", "Wendy-Workshop-2027!", "workshop")
    customer, tool, booking = _returned_hire(client, token, price="45.00", deposit="100.00")
    bid = booking["booking_id"]
    charge = _write(client, workshop_token, bid).json()
    did = charge["damage_charge_id"]
    client.post(f"/api/damage-charges/{did}/approve", json={"approved_cost": "80.00"}, headers=bearer(token))
    settled = client.post(f"/api/bookings/{bid}/settle", headers=bearer(token)).json()
    receipt_one = settled["receipt_document_id"]
    assert settled["damage_total"] == "80.00"
    # the cost is put right on the closed hire: the approval no longer holds and the hire stays closed
    fixed = client.post(f"/api/damage-charges/{did}/correct-cost",
                        json={"old_cost": "80.00", "new_cost": "60.00", "reason": "Overcharged"}, headers=bearer(workshop_token))
    assert fixed.status_code == 200 and fixed.json()["state"] == "reapproval_required"
    still = client.get(f"/api/bookings/{bid}", headers=bearer(token)).json()
    assert still["state"] == "closed"
    # the new manager approval recomputes the settlement and issues a corrected receipt
    approved = client.post(f"/api/damage-charges/{did}/approve", json={"approved_cost": "60.00"}, headers=bearer(token))
    assert approved.status_code == 200 and approved.json()["corrected_receipt_required"] is True
    corrected_id = approved.json()["corrected_receipt_document_id"]
    assert corrected_id and corrected_id != receipt_one
    view = client.get(f"/api/bookings/{bid}", headers=bearer(token)).json()
    assert view["damage_total"] == "60.00" and view["receipt_document_id"] == corrected_id
    # only the last version counts: the older receipt is marked superseded
    from app import store
    docs = store.get().read("documents", {"shop_id": shop_id, "booking_id": bid}, order="id")
    superseded = {d["document_id"]: d["superseded"] for d in docs}
    assert superseded[receipt_one] is True and superseded[corrected_id] is False


def test_revise_needs_the_description_the_cost_and_the_photo(client):
    token, shop_id, owner_id = signed_in(client)
    workshop_token, _ = staff_token(client, token, "Wendy Workshop", "wendy@example.com",
                                    "Wendy-Workshop-2027!", "workshop")
    customer, tool, booking = _returned_hire(client, token, number="HD-001")
    bid = booking["booking_id"]
    did = _write(client, workshop_token, bid).json()["damage_charge_id"]
    # a request missing the required 'photo' is refused naming it, and nothing is stored
    no_photo = client.post(f"/api/damage-charges/{did}/revise",
                           data={"description": "Cracked housing revised", "cost": "85.00"},
                           headers=bearer(workshop_token))
    assert no_photo.status_code == 422 and no_photo.json().get("field") == "photo"
    no_cost = client.post(f"/api/damage-charges/{did}/revise", data={"description": "Cracked housing revised"},
                          files={"photo": ("damage2.png", PNG, "image/png")}, headers=bearer(workshop_token))
    assert no_cost.status_code == 422 and no_cost.json().get("field") == "cost"
    no_description = client.post(f"/api/damage-charges/{did}/revise", data={"cost": "85.00"},
                                 files={"photo": ("damage2.png", PNG, "image/png")}, headers=bearer(workshop_token))
    assert no_description.status_code == 422 and no_description.json().get("field") == "description"
    listed = client.get(f"/api/bookings/{bid}/damage-charges", headers=bearer(token)).json()["damage_charges"]
    assert listed[0]["cost"] == "80.00" and listed[0]["description"] == "Cracked housing"
    assert listed[0]["state"] == "pending_approval"
    # with the photo, the cost and the description the rewrite is taken
    revised = client.post(f"/api/damage-charges/{did}/revise",
                          data={"description": "Cracked housing revised", "cost": "85.00"},
                          files={"photo": ("damage2.png", PNG + b"2", "image/png")},
                          headers=bearer(workshop_token))
    assert revised.status_code == 200, revised.text
    assert revised.json()["cost"] == "85.00" and revised.json()["state"] == "pending_approval"
