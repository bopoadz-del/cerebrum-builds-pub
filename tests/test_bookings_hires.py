"""Booking days, the deposit, hand out, taking back, late fees and settlement."""

from __future__ import annotations

import threading

from conftest import (add_booking, add_customer, add_tool, bearer, booked_hire, day, hand_out, login, return_tool,
                      signed_in, staff_token)


def test_a_tool_has_one_booking_for_any_day_and_the_clash_names_the_days(client):
    token, shop_id, owner_id = signed_in(client)
    customer = add_customer(client, token)
    other = add_customer(client, token, name="Other Customer", phone="0400999888", email="other@example.com")
    tool = add_tool(client, token, number="HD-001")
    first = add_booking(client, token, tool["tool_id"], customer["customer_id"], day(2), day(4))
    clash = client.post("/api/bookings", json={"tool_id": tool["tool_id"], "customer_id": other["customer_id"],
                                               "from_date": day(3), "to_date": day(5)}, headers=bearer(token))
    assert clash.status_code == 409
    assert day(3) in clash.json()["detail"] and day(4) in clash.json()["detail"]
    # different days are fine
    assert client.post("/api/bookings", json={"tool_id": tool["tool_id"], "customer_id": other["customer_id"],
                                              "from_date": day(5), "to_date": day(6)}, headers=bearer(token)).status_code == 200
    # free tools read the same day rows
    free = client.get("/api/tools/free", params={"from_date": day(2), "to_date": day(3)}, headers=bearer(token)).json()
    assert free["tools"] == []
    free_later = client.get("/api/tools/free", params={"from_date": day(10), "to_date": day(11)}, headers=bearer(token)).json()
    assert [t["number"] for t in free_later["tools"]] == ["HD-001"]
    # a reversed range is refused where it is entered
    bad = client.get("/api/tools/free", params={"from_date": day(11), "to_date": day(10)}, headers=bearer(token))
    assert bad.status_code == 422 and bad.json().get("field") == "to_date"


def test_two_counters_booking_the_same_days_at_once_get_one_booking(client):
    token, shop_id, owner_id = signed_in(client)
    customer = add_customer(client, token)
    tool = add_tool(client, token, number="HD-001")
    counter_a, _ = staff_token(client, token, "Counter A", "a@example.com", "Counter-A-2027!", "counter")
    counter_b, _ = staff_token(client, token, "Counter B", "b@example.com", "Counter-B-2027!", "counter")
    results = []

    def book(tok):
        r = client.post("/api/bookings", json={"tool_id": tool["tool_id"], "customer_id": customer["customer_id"],
                                               "from_date": day(3), "to_date": day(4)}, headers=bearer(tok))
        results.append(r.status_code)

    threads = [threading.Thread(target=book, args=(counter_a,)), threading.Thread(target=book, args=(counter_b,))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == [200, 409], results
    from app import store
    assert store.get().count("booking_days", {"shop_id": shop_id, "tool_id": tool["tool_id"], "day": day(3)}) == 1


def test_deposit_is_taken_once_for_the_booking_amount_only(client):
    token, shop_id, owner_id = signed_in(client)
    customer = add_customer(client, token)
    tool = add_tool(client, token, number="HD-001", deposit="100.00")
    booking = add_booking(client, token, tool["tool_id"], customer["customer_id"], day(0), day(1))
    wrong = client.post(f"/api/bookings/{booking['booking_id']}/deposit", json={"amount": "90.00"}, headers=bearer(token))
    assert wrong.status_code == 422 and wrong.json().get("field") == "amount"
    first = client.post(f"/api/bookings/{booking['booking_id']}/deposit", json={"amount": "100.00"}, headers=bearer(token))
    assert first.status_code == 200 and first.json()["state"] == "held"
    second = client.post(f"/api/bookings/{booking['booking_id']}/deposit", json={"amount": "100.00"}, headers=bearer(token))
    assert second.status_code == 409
    assert client.get(f"/api/bookings/{booking['booking_id']}", headers=bearer(token)).json()["deposit_state"] == "held"


def test_hand_out_needs_the_deposit_the_id_photo_and_a_usable_tool(client):
    token, shop_id, owner_id = signed_in(client)
    customer = add_customer(client, token)
    tool = add_tool(client, token, number="HD-001")
    booking = add_booking(client, token, tool["tool_id"], customer["customer_id"], day(-1), day(0))
    bid = booking["booking_id"]
    # no deposit yet: refused and it says so
    refused = client.post(f"/api/bookings/{bid}/hand-out", data={"condition": "Clean"},
                          files={"photo": ("h.png", b"\x89PNG\r\n\x1a\nh", "image/png")}, headers=bearer(token))
    assert refused.status_code == 409 and "deposit" in refused.json()["detail"]
    client.post(f"/api/bookings/{bid}/deposit", json={"amount": "100.00"}, headers=bearer(token))
    # the customer's ID photo is not on file: refused
    from app import store
    store.get().update("customers", {"id_photo_file_id": None}, {"shop_id": shop_id, "customer_id": customer["customer_id"]})
    no_photo = client.post(f"/api/bookings/{bid}/hand-out", data={"condition": "Clean"},
                           files={"photo": ("h.png", b"\x89PNG\r\n\x1a\nh", "image/png")}, headers=bearer(token))
    assert no_photo.status_code == 409 and "ID photo" in no_photo.json()["detail"]
    store.get().update("customers", {"id_photo_file_id": "file_0000000000000001"},
                       {"shop_id": shop_id, "customer_id": customer["customer_id"]})
    # the tool is in repair: refused, naming the repair
    repair = client.post(f"/api/tools/{tool['tool_id']}/repairs", json={"reason": "Check", "started_on": day(0)},
                         headers=bearer(token)).json()
    in_repair = client.post(f"/api/bookings/{bid}/hand-out", data={"condition": "Clean"},
                            files={"photo": ("h.png", b"\x89PNG\r\n\x1a\nh", "image/png")}, headers=bearer(token))
    assert in_repair.status_code == 409 and repair["repair_id"] in in_repair.json()["detail"]
    client.post(f"/api/repairs/{repair['repair_id']}/close", json={"outcome": "return_to_service", "closed_on": day(0)},
                headers=bearer(token))
    done = hand_out(client, token, bid)
    assert done["state"] == "handed_out" and done["tool_state"] == "on_hire"
    assert client.get(f"/api/tools/{tool['tool_id']}", headers=bearer(token)).json()["state"] == "on_hire"
    # nothing is handed out twice on one booking
    twice = client.post(f"/api/bookings/{bid}/hand-out", data={"condition": "Clean again"},
                        files={"photo": ("h.png", b"\x89PNG\r\n\x1a\nh", "image/png")}, headers=bearer(token))
    assert twice.status_code == 409


def test_cancel_releases_the_days_and_gives_the_deposit_back_in_full(client):
    token, shop_id, owner_id = signed_in(client)
    customer, tool, booking = booked_hire(client, token, number="HD-001")
    bid = booking["booking_id"]
    cancelled = client.post(f"/api/bookings/{bid}/cancel", headers=bearer(token))
    assert cancelled.status_code == 200
    body = cancelled.json()
    assert body["state"] == "cancelled" and body["deposit_state"] == "refunded"
    assert day(0) in body["released_days"] and day(1) in body["released_days"]
    # the days are free again
    again = client.post("/api/bookings", json={"tool_id": tool["tool_id"], "customer_id": customer["customer_id"],
                                               "from_date": day(0), "to_date": day(1)}, headers=bearer(token))
    assert again.status_code == 200
    # a cancelled booking is not handed out or cancelled again
    assert client.post(f"/api/bookings/{bid}/hand-out", data={"condition": "x"},
                       files={"photo": ("h.png", b"\x89PNG\r\n\x1a\nh", "image/png")}, headers=bearer(token)).status_code == 409
    assert client.post(f"/api/bookings/{bid}/cancel", headers=bearer(token)).status_code == 409


def test_return_counts_late_days_after_the_booked_to_date_and_refuses_bad_days(client):
    token, shop_id, owner_id = signed_in(client)
    customer, tool, booking = booked_hire(client, token, number="HD-001", price="45.00", from_offset=-4, to_offset=-3)
    bid = booking["booking_id"]
    hand_out(client, token, bid)
    future = client.post(f"/api/bookings/{bid}/return", data={"returned_on": day(1), "condition": "x"},
                         files={"photo": ("r.png", b"\x89PNG\r\n\x1a\nr", "image/png")}, headers=bearer(token))
    assert future.status_code == 422 and future.json().get("field") == "returned_on"
    early = client.post(f"/api/bookings/{bid}/return", data={"returned_on": day(-5), "condition": "x"},
                        files={"photo": ("r.png", b"\x89PNG\r\n\x1a\nr", "image/png")}, headers=bearer(token))
    assert early.status_code == 422 and early.json().get("field") == "returned_on"
    back = return_tool(client, token, bid, day(0))
    assert back["late_days"] == 3 and back["late_fee_amount"] == "135.00"
    assert back["state"] == "returned" and back["tool_state"] == "available"
    # a return needs its condition and photo
    from app import store
    other = booked_hire(client, token, number="HD-002", from_offset=-1, to_offset=-1)[2]
    hand_out(client, token, other["booking_id"])
    no_photo = client.post(f"/api/bookings/{other['booking_id']}/return",
                           data={"returned_on": day(0), "condition": "ok"}, headers=bearer(token))
    assert no_photo.status_code == 422 and no_photo.json().get("field") == "photo"


def test_only_the_manager_waives_a_late_fee_once_with_a_reason(client):
    token, shop_id, owner_id = signed_in(client)
    counter_token, _ = staff_token(client, token, "Casey Counter", "casey@example.com", "Casey-Counter-2027!", "counter")
    customer, tool, booking = booked_hire(client, token, number="HD-001", from_offset=-4, to_offset=-3)
    bid = booking["booking_id"]
    hand_out(client, token, bid)
    return_tool(client, token, bid, day(0))
    denied = client.post(f"/api/bookings/{bid}/late-fee/waive", json={"reason": "goodwill"}, headers=bearer(counter_token))
    assert denied.status_code == 403
    waived = client.post(f"/api/bookings/{bid}/late-fee/waive", json={"reason": "Manager goodwill"}, headers=bearer(token))
    assert waived.status_code == 200 and waived.json()["state"] == "waived"
    view = client.get(f"/api/bookings/{bid}", headers=bearer(token)).json()
    assert view["late_fee_state"] == "waived" and view["waiver_reason"] == "Manager goodwill"
    assert view["waived_by"] == owner_id and view["late_fee_gst"] == "0.00"
    twice = client.post(f"/api/bookings/{bid}/late-fee/waive", json={"reason": "again"}, headers=bearer(token))
    assert twice.status_code == 409


def test_settlement_takes_charges_from_the_deposit_and_records_a_shortfall(client):
    token, shop_id, owner_id = signed_in(client)
    customer, tool, booking = booked_hire(client, token, number="HD-001", price="45.00", deposit="100.00",
                                          from_offset=-4, to_offset=-3)
    bid = booking["booking_id"]
    hand_out(client, token, bid)
    returned = return_tool(client, token, bid, day(0))
    # settled only after the tool is back: it is back; the late fee alone is 135.00 with GST 13.50 over a 100.00 deposit
    settled = client.post(f"/api/bookings/{bid}/settle", headers=bearer(token))
    assert settled.status_code == 200, settled.text
    body = settled.json()
    assert body["state"] == "closed"
    assert body["hire_charge"] == "90.00" and body["hire_gst"] == "9.00"
    assert body["late_fee"] == "135.00" and body["late_fee_gst"] == "13.50"
    assert body["total_gst"] == "22.50"
    assert body["deposit_taken"] == "100.00" and body["deposit_applied"] == "100.00" and body["deposit_returned"] == "0.00"
    # GST is added on top of each charge and shown as its own line, held apart: only the 135.00 late fee is
    # measured against the 100.00 deposit, so 35.00 stands owed
    assert body["shortfall_owed"] == "35.00" and body["shortfall_state"] == "owed"
    # the deposit was used up and the hire ended all the same
    view = client.get(f"/api/bookings/{bid}", headers=bearer(token)).json()
    assert view["state"] == "closed" and view["deposit_state"] == "settled"
    # a second settlement is refused, and so is a waiver after closure
    assert client.post(f"/api/bookings/{bid}/settle", headers=bearer(token)).status_code == 409
    assert client.post(f"/api/bookings/{bid}/late-fee/waive", json={"reason": "late"}, headers=bearer(token)).status_code == 409
    # a shortfall owed blocks removal of the customer until it is recorded paid or written off
    assert client.delete(f"/api/customers/{customer['customer_id']}", headers=bearer(token)).status_code == 409
    paid = client.post(f"/api/bookings/{bid}/shortfall", json={"action": "paid", "reason": "Paid at the counter"},
                       headers=bearer(token))
    assert paid.status_code == 200 and paid.json()["shortfall_state"] == "paid"
    assert client.post(f"/api/bookings/{bid}/shortfall", json={"action": "paid", "reason": "again"},
                       headers=bearer(token)).status_code == 409
    assert client.delete(f"/api/customers/{customer['customer_id']}", headers=bearer(token)).status_code == 200


def test_settlement_gives_back_the_rest_when_charges_are_less_than_the_deposit(client):
    token, shop_id, owner_id = signed_in(client)
    customer, tool, booking = booked_hire(client, token, number="HD-001", price="45.00", deposit="100.00",
                                          from_offset=-1, to_offset=-1)
    bid = booking["booking_id"]
    hand_out(client, token, bid)
    back = return_tool(client, token, bid, day(0))
    assert back["late_days"] == 1 and back["late_fee_amount"] == "45.00"
    body = client.post(f"/api/bookings/{bid}/settle", headers=bearer(token)).json()
    # the 45.00 late fee comes from the deposit and the rest goes back; its GST is shown apart, not taken
    assert body["deposit_applied"] == "45.00" and body["deposit_returned"] == "55.00"
    assert body["shortfall_owed"] == "0.00" and body["shortfall_state"] == "none"


def test_a_hire_is_handed_out_once_and_nothing_is_handed_out_after_return(client):
    token, shop_id, owner_id = signed_in(client)
    customer, tool, booking = booked_hire(client, token, number="HD-001", from_offset=-1, to_offset=0)
    bid = booking["booking_id"]
    hand_out(client, token, bid)
    return_tool(client, token, bid, day(0))
    again = client.post(f"/api/bookings/{bid}/hand-out", data={"condition": "again"},
                        files={"photo": ("h.png", b"\x89PNG\r\n\x1a\nh", "image/png")}, headers=bearer(token))
    assert again.status_code == 409
    assert client.get(f"/api/bookings/{bid}", headers=bearer(token)).json()["state"] == "returned"


PNG = b"\x89PNG\r\n\x1a\ndamage-photo"


def test_settlement_takes_only_the_charges_from_the_deposit_and_holds_the_gst_apart(client):
    token, shop_id, owner_id = signed_in(client)
    workshop_token, _ = staff_token(client, token, "Wendy Workshop", "wendy@example.com",
                                    "Wendy-Workshop-2027!", "workshop")
    customer, tool, booking = booked_hire(client, token, number="HD-001", price="45.00", deposit="100.00",
                                          from_offset=-1, to_offset=0)
    bid = booking["booking_id"]
    hand_out(client, token, bid)
    back = return_tool(client, token, bid, day(0))
    assert back["late_days"] == 0 and back["late_fee_amount"] == "0.00"
    charge = client.post(f"/api/bookings/{bid}/damage-charges",
                         data={"description": "Cracked housing", "cost": "80.00"},
                         files={"photo": ("damage.png", PNG, "image/png")}, headers=bearer(workshop_token)).json()
    approved = client.post(f"/api/damage-charges/{charge['damage_charge_id']}/approve",
                           json={"approved_cost": "80.00"}, headers=bearer(token))
    assert approved.status_code == 200, approved.text
    settled = client.post(f"/api/bookings/{bid}/settle", headers=bearer(token))
    assert settled.status_code == 200, settled.text
    body = settled.json()
    # the only charge is the approved damage of 80.00: 80.00 is taken from the 100.00 deposit and 20.00 goes back
    assert body["state"] == "closed" and body["late_fee"] == "0.00" and body["damage_total"] == "80.00"
    assert body["deposit_taken"] == "100.00"
    assert body["deposit_applied"] == "80.00" and body["deposit_returned"] == "20.00"
    assert body["shortfall_owed"] == "0.00" and body["shortfall_state"] == "none"
    # the GST of 8.00 on the damage and 9.00 on the two-day hire charge is shown as its own line, held apart
    assert body["damage_gst"] == "8.00" and body["hire_gst"] == "9.00" and body["total_gst"] == "17.00"


def test_settlement_counts_a_waived_late_fee_as_zero(client):
    token, shop_id, owner_id = signed_in(client)
    customer, tool, booking = booked_hire(client, token, number="HD-001", price="45.00", deposit="100.00",
                                          from_offset=-4, to_offset=-3)
    bid = booking["booking_id"]
    hand_out(client, token, bid)
    back = return_tool(client, token, bid, day(0))
    assert back["late_days"] == 3 and back["late_fee_amount"] == "135.00"
    waived = client.post(f"/api/bookings/{bid}/late-fee/waive", json={"reason": "Manager goodwill"},
                         headers=bearer(token))
    assert waived.status_code == 200 and waived.json()["state"] == "waived"
    settled = client.post(f"/api/bookings/{bid}/settle", headers=bearer(token))
    assert settled.status_code == 200, settled.text
    body = settled.json()
    # the fee the manager waived is not charged on settlement
    assert body["state"] == "closed" and body["late_fee"] == "0.00" and body["late_fee_gst"] == "0.00"
    assert body["deposit_applied"] == "0.00" and body["deposit_returned"] == "100.00"
    assert body["shortfall_owed"] == "0.00" and body["shortfall_state"] == "none"


def test_after_an_amendment_the_settlement_takes_the_late_fee_without_its_gst(client):
    token, shop_id, owner_id = signed_in(client)
    customer, tool, booking = booked_hire(client, token, number="HD-001", price="45.00", deposit="100.00",
                                          from_offset=-4, to_offset=-3)
    bid = booking["booking_id"]
    hand_out(client, token, bid)
    return_tool(client, token, bid, day(0))
    amended = client.post(f"/api/bookings/{bid}/amend",
                          json={"from_date": day(-4), "to_date": day(-2), "reason": "Booked to date was a day early"},
                          headers=bearer(token))
    assert amended.status_code == 200, amended.text
    assert amended.json()["late_days"] == 2 and amended.json()["late_fee_amount"] == "90.00"
    settled = client.post(f"/api/bookings/{bid}/settle", headers=bearer(token))
    assert settled.status_code == 200, settled.text
    body = settled.json()
    # two late days at 45.00 is the only charge: 90.00 from the 100.00 deposit and 10.00 back
    assert body["late_fee"] == "90.00" and body["late_fee_gst"] == "9.00"
    assert body["deposit_applied"] == "90.00" and body["deposit_returned"] == "10.00"
    assert body["shortfall_owed"] == "0.00"
