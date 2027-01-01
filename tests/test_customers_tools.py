"""Customers and their ID photo, tools and their price, repairs, and the files the product serves."""

from __future__ import annotations

import base64

from conftest import add_booking, add_customer, add_tool, bearer, day, signed_in, staff_token

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8AARQMGAAH/AgHn4B9WAAAAAElFTkSuQmCC")


def test_customer_with_id_photo_and_correction_keeps_old_value(client):
    token, shop_id, owner_id = signed_in(client)
    made = add_customer(client, token, name="Jamie Customer", phone="0400111222")
    assert made["state"] == "active" and made["name"] == "Jamie Customer"
    read = client.get(f"/api/customers/{made['customer_id']}", headers=bearer(token)).json()
    assert read["has_id_photo"] is True and read["shortfall_owed"] == "0.00"
    # correcting keeps the old value beside the new with who and why
    fixed = client.patch(f"/api/customers/{made['customer_id']}",
                         json={"name": "Jamie Customer", "phone": "0400111223", "email": "jamie@example.com",
                               "reason": "Phone corrected"}, headers=bearer(token))
    assert fixed.status_code == 200 and fixed.json()["phone"] == "0400111223"
    from app import store
    rows = store.get().read("corrections", {"shop_id": shop_id, "entity_id": made["customer_id"]})
    assert any(r["field_name"] == "phone" and r["old_value"] == "0400111222" and r["new_value"] == "0400111223"
               and r["reason"] == "Phone corrected" and r["corrected_by"] == owner_id for r in rows)


def test_customer_needs_name_phone_and_photo(client):
    token, shop_id, owner_id = signed_in(client)
    missing = client.post("/api/customers", data={"name": "No Phone"},
                          files={"id_photo": ("id.png", b"bytes", "image/png")}, headers=bearer(token))
    assert missing.status_code == 422 and missing.json().get("field") == "phone"
    no_photo = client.post("/api/customers", data={"name": "No Photo", "phone": "0400"}, headers=bearer(token))
    assert no_photo.status_code == 422
    from app import store
    assert store.get().count("customers", {"shop_id": shop_id}) == 0


def test_file_kind_is_sniffed_from_bytes_and_served_with_nosniff(client):
    token, shop_id, owner_id = signed_in(client)
    # a PNG named ".txt" is still a PNG: safe, shown inline
    photo = client.post("/api/customers", data={"name": "Sniffed", "phone": "0400111222"},
                        files={"id_photo": ("id.txt", PNG, "text/plain")}, headers=bearer(token)).json()
    got = client.get(f"/api/files/{photo['id_photo_file_id']}", headers=bearer(token))
    assert got.status_code == 200
    assert got.headers["content-type"].startswith("image/png")
    assert got.headers["x-content-type-options"] == "nosniff"
    assert got.headers["content-disposition"].startswith("inline")
    assert got.content == PNG
    # an HTML file named ".png" is not shown inline: it goes out as a download, never guessed
    html = b"<html><script>alert(1)</script></html>"
    replaced = client.post(f"/api/customers/{photo['customer_id']}/id-photo",
                           files={"id_photo": ("id.png", html, "image/png")}, headers=bearer(token))
    assert replaced.status_code == 200
    body = replaced.json()
    assert body["detected_kind"] == "text/html" and body["safe_to_display"] is False
    served = client.get(f"/api/files/{body['file_id']}", headers=bearer(token))
    assert served.headers["content-disposition"].startswith("attachment")
    assert served.headers["x-content-type-options"] == "nosniff"
    assert served.content == html
    # the old original file is kept
    assert client.get(f"/api/files/{photo['id_photo_file_id']}", headers=bearer(token)).status_code == 200


def test_customer_not_removed_while_a_booking_stands(client):
    token, shop_id, owner_id = signed_in(client)
    customer = add_customer(client, token)
    tool = add_tool(client, token)
    booking = add_booking(client, token, tool["tool_id"], customer["customer_id"], day(0), day(1))
    refused = client.delete(f"/api/customers/{customer['customer_id']}", headers=bearer(token))
    assert refused.status_code == 409
    client.post(f"/api/bookings/{booking['booking_id']}/cancel", headers=bearer(token))
    removed = client.delete(f"/api/customers/{customer['customer_id']}", headers=bearer(token))
    assert removed.status_code == 200 and removed.json()["state"] == "removed"
    # a removed customer is final and cannot be booked
    again = client.post("/api/bookings", json={"tool_id": tool["tool_id"], "customer_id": customer["customer_id"],
                                               "from_date": day(5), "to_date": day(6)}, headers=bearer(token))
    assert again.status_code == 409


def test_tool_number_is_unique_in_the_shop_and_another_shop_may_use_it(client):
    token, shop_id, owner_id = signed_in(client)
    tool = add_tool(client, token, number="HD-001")
    dup = client.post("/api/tools", json={"number": "HD-001", "daily_price": "45.00", "deposit": "100.00"},
                      headers=bearer(token))
    assert dup.status_code == 422 and dup.json().get("field") == "number"
    second = client.post("/api/shops", json={"name": "Second Shop"}, headers=bearer(token)).json()
    assert add_tool(client, token, number="HD-001")["number"] == "HD-001"


def test_only_the_manager_changes_price_and_existing_bookings_keep_theirs(client):
    token, shop_id, owner_id = signed_in(client)
    counter_token, _ = staff_token(client, token, "Casey Counter", "casey@example.com", "Casey-Counter-2027!", "counter")
    tool = add_tool(client, token, number="HD-001", daily_price="45.00", deposit="100.00")
    customer = add_customer(client, token)
    booking = add_booking(client, token, tool["tool_id"], customer["customer_id"], day(1), day(2))
    denied = client.patch(f"/api/tools/{tool['tool_id']}",
                          json={"number": "HD-001", "daily_price": "50.00", "deposit": "120.00", "reason": "Season rate"},
                          headers=bearer(counter_token))
    assert denied.status_code == 403
    changed = client.patch(f"/api/tools/{tool['tool_id']}",
                           json={"number": "HD-001", "daily_price": "50.00", "deposit": "120.00", "reason": "Season rate"},
                           headers=bearer(token))
    assert changed.status_code == 200 and changed.json()["daily_price"] == "50.00"
    # the booking made before keeps its own figures
    kept = client.get(f"/api/bookings/{booking['booking_id']}", headers=bearer(token)).json()
    assert kept["daily_price"] == "45.00" and kept["deposit"] == "100.00" and kept["hire_charge"] == "90.00"
    # a new booking uses the new price; the price history has the change
    later = add_booking(client, token, tool["tool_id"], customer["customer_id"], day(5), day(6))
    assert later["daily_price"] == "50.00" and later["hire_charge"] == "100.00"
    from app import store
    history = store.get().read("price_history", {"shop_id": shop_id, "tool_id": tool["tool_id"]}, order="id")
    assert history[-1]["old_daily_price"].__str__() in ("45.00", "45") and str(history[-1]["new_daily_price"]) == "50.00"


def test_tool_in_repair_cannot_be_booked_or_handed_out_and_repair_closes_once(client):
    token, shop_id, owner_id = signed_in(client)
    workshop_token, _ = staff_token(client, token, "Wendy Workshop", "wendy@example.com", "Wendy-Workshop-2027!", "workshop")
    counter_token, _ = staff_token(client, token, "Casey Counter", "casey@example.com", "Casey-Counter-2027!", "counter")
    tool = add_tool(client, token, number="HD-001")
    customer = add_customer(client, token)
    opened = client.post(f"/api/tools/{tool['tool_id']}/repairs", json={"reason": "Motor bearing worn", "started_on": day(0)},
                         headers=bearer(workshop_token))
    assert opened.status_code == 200 and opened.json()["tool_state"] == "in_repair"
    repair_id = opened.json()["repair_id"]
    # a second open repair on the same tool is refused
    again = client.post(f"/api/tools/{tool['tool_id']}/repairs", json={"reason": "again", "started_on": day(0)},
                        headers=bearer(workshop_token))
    assert again.status_code == 409
    # booking while in repair is refused, naming the repair
    refused = client.post("/api/bookings", json={"tool_id": tool["tool_id"], "customer_id": customer["customer_id"],
                                                 "from_date": day(2), "to_date": day(3)}, headers=bearer(counter_token))
    assert refused.status_code == 409 and "repair" in refused.json()["detail"]
    # a counter staff member may not close a repair; only a manager records out of use
    denied = client.post(f"/api/repairs/{repair_id}/close", json={"outcome": "return_to_service", "closed_on": day(0)},
                         headers=bearer(counter_token))
    assert denied.status_code == 403
    no_out = client.post(f"/api/repairs/{repair_id}/close", json={"outcome": "out_of_use", "closed_on": day(0)},
                         headers=bearer(workshop_token))
    assert no_out.status_code == 403
    closed = client.post(f"/api/repairs/{repair_id}/close", json={"outcome": "return_to_service", "closed_on": day(0),
                                                                  "note": "Bearing replaced"}, headers=bearer(workshop_token))
    assert closed.status_code == 200 and closed.json()["tool_state"] == "available"
    # closing twice is refused and the repair stays on the history
    twice = client.post(f"/api/repairs/{repair_id}/close", json={"outcome": "return_to_service", "closed_on": day(0)},
                        headers=bearer(workshop_token))
    assert twice.status_code == 409
    history = client.get(f"/api/tools/{tool['tool_id']}/repairs", headers=bearer(workshop_token)).json()["repairs"]
    assert len(history) == 1 and history[0]["state"] == "closed_returned"
    # now the tool can be booked again
    assert client.post("/api/bookings", json={"tool_id": tool["tool_id"], "customer_id": customer["customer_id"],
                                              "from_date": day(2), "to_date": day(3)}, headers=bearer(counter_token)).status_code == 200


def test_tool_out_of_use_and_removed_are_final(client):
    token, shop_id, owner_id = signed_in(client)
    workshop_token, _ = staff_token(client, token, "Wendy Workshop", "wendy@example.com", "Wendy-Workshop-2027!", "workshop")
    tool = add_tool(client, token, number="HD-001")
    opened = client.post(f"/api/tools/{tool['tool_id']}/repairs", json={"reason": "Cracked frame", "started_on": day(0)},
                         headers=bearer(workshop_token)).json()
    out = client.post(f"/api/repairs/{opened['repair_id']}/close", json={"outcome": "out_of_use", "closed_on": day(0)},
                      headers=bearer(token))
    assert out.status_code == 200 and out.json()["tool_state"] == "out_of_use"
    again = client.post(f"/api/tools/{tool['tool_id']}/repairs", json={"reason": "x", "started_on": day(0)},
                        headers=bearer(workshop_token))
    assert again.status_code == 409
    assert client.delete(f"/api/tools/{tool['tool_id']}", headers=bearer(token)).status_code == 200
    assert client.delete(f"/api/tools/{tool['tool_id']}", headers=bearer(token)).status_code == 409


def test_tool_is_not_removed_while_a_booking_or_open_hire_stands(client):
    token, shop_id, owner_id = signed_in(client)
    customer = add_customer(client, token)
    tool = add_tool(client, token, number="HD-001")
    booking = add_booking(client, token, tool["tool_id"], customer["customer_id"], day(0), day(1))
    refused = client.delete(f"/api/tools/{tool['tool_id']}", headers=bearer(token))
    assert refused.status_code == 409 and booking["booking_id"] in refused.json()["detail"]
    client.post(f"/api/bookings/{booking['booking_id']}/deposit", json={"amount": "100.00"}, headers=bearer(token))
    from conftest import hand_out
    hand_out(client, token, booking["booking_id"])
    on_hire = client.delete(f"/api/tools/{tool['tool_id']}", headers=bearer(token))
    assert on_hire.status_code == 409
    from conftest import return_tool
    return_tool(client, token, booking["booking_id"], day(1) if day(1) <= day(0) else day(0))
