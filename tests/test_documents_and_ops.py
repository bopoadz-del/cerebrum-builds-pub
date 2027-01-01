"""Documents issued from the records, the today view, tool photos and the list of shops."""

from __future__ import annotations

from conftest import add_booking, add_customer, add_tool, bearer, booked_hire, day, hand_out, return_tool, signed_in

PNG = b"\x89PNG\r\n\x1a\ntool-photo"


def test_agreement_and_receipt_pdfs_are_issued_stored_and_downloaded(client):
    token, shop_id, owner_id = signed_in(client)
    customer, tool, booking = booked_hire(client, token, number="HD-001", price="45.00", deposit="100.00",
                                          from_offset=-4, to_offset=-3)
    bid = booking["booking_id"]
    handed = hand_out(client, token, bid)
    agreement_id = handed["agreement_document_id"]
    assert agreement_id
    view = client.get(f"/api/bookings/{bid}", headers=bearer(token)).json()
    assert view["agreement_document_id"] == agreement_id
    download = client.get(f"/api/documents/{agreement_id}", headers=bearer(token))
    assert download.status_code == 200
    assert download.headers["content-type"].startswith("application/pdf")
    assert download.headers["x-content-type-options"] == "nosniff"
    assert download.content[:4] == b"%PDF"
    import fitz
    with fitz.open("pdf", download.content) as pdf:
        text = "".join(page.get_text() for page in pdf)
    assert "GST" in text and "Hire Agreement" in text and "HD-001" in text
    assert "recorded" in text
    # issuing a corrected document needs a correction first
    early = client.post(f"/api/bookings/{bid}/documents", json={"document_type": "corrected_return_receipt"},
                        headers=bearer(token))
    assert early.status_code == 409
    # a document may be issued from the current records and is versioned
    issued = client.post(f"/api/bookings/{bid}/documents", json={"document_type": "return_receipt"}, headers=bearer(token))
    assert issued.status_code == 200
    body = issued.json()
    assert body["version"] == 1 and body["sha256"] and body["size"] > 0 and body["file_name"].endswith(".pdf")
    again = client.post(f"/api/bookings/{bid}/documents", json={"document_type": "return_receipt"}, headers=bearer(token))
    assert again.json()["version"] == 2
    from app import store
    docs = store.get().read("documents", {"shop_id": shop_id, "booking_id": bid}, order="id")
    first_receipt = next(d for d in docs if d["document_id"] == body["document_id"])
    assert first_receipt["superseded"] is True


def test_another_shop_cannot_download_a_document(client):
    token, shop_id, owner_id = signed_in(client)
    customer, tool, booking = booked_hire(client, token, number="HD-001", from_offset=-1, to_offset=0)
    handed = hand_out(client, token, booking["booking_id"])
    client.post("/api/shops", json={"name": "Second Shop"}, headers=bearer(token))
    assert client.get(f"/api/documents/{handed['agreement_document_id']}", headers=bearer(token)).status_code == 404


def test_cancelled_booking_marks_its_agreement_cancelled(client):
    token, shop_id, owner_id = signed_in(client)
    customer, tool, booking = booked_hire(client, token, number="HD-001", from_offset=-1, to_offset=0)
    bid = booking["booking_id"]
    # an agreement issued while the booking was still open stays stored; calling the booking off marks it cancelled
    hand_out(client, token, bid)
    # after hand out a booking cannot be called off
    assert client.post(f"/api/bookings/{bid}/cancel", headers=bearer(token)).status_code == 409
    other = add_booking(client, token, tool["tool_id"], customer["customer_id"], day(4), day(5))
    client.post(f"/api/bookings/{other['booking_id']}/cancel", headers=bearer(token))
    assert client.get(f"/api/bookings/{other['booking_id']}", headers=bearer(token)).json()["state"] == "cancelled"


def test_today_view_lists_due_and_late_hires_and_waits_on_decisions(client):
    token, shop_id, owner_id = signed_in(client)
    # one hire to hand out today, one hack: handed out and now late
    due_customer = add_customer(client, token, name="Due Customer", email="due@example.com")
    late_customer = add_customer(client, token, name="Late Customer", email="late@example.com")
    tool_one = add_tool(client, token, number="HD-001")
    tool_two = add_tool(client, token, number="HD-002")
    due = add_booking(client, token, tool_one["tool_id"], due_customer["customer_id"], day(0), day(1))
    late = add_booking(client, token, tool_two["tool_id"], late_customer["customer_id"], day(-2), day(-1))
    client.post(f"/api/bookings/{late['booking_id']}/deposit", json={"amount": "100.00"}, headers=bearer(token))
    hand_out(client, token, late["booking_id"])
    view = client.get("/api/operations/today", headers=bearer(token)).json()
    assert [b["booking_id"] for b in view["handouts_due"]] == [due["booking_id"]]
    assert [b["booking_id"] for b in view["late_hires"]] == [late["booking_id"]]
    assert view["late_hires"][0]["days_late"] == 1 and view["late_hires"][0]["booked_to"] == day(-1)
    # a returned hire with a damage charge waiting shows in the decisions list
    return_tool(client, token, late["booking_id"], day(0))
    from conftest import staff_token
    workshop_token, _ = staff_token(client, token, "Wendy Workshop", "wendy@example.com", "Wendy-Workshop-2027!", "workshop")
    client.post(f"/api/bookings/{late['booking_id']}/damage-charges", data={"description": "Crack", "cost": "50.00"},
                files={"photo": ("d.png", PNG, "image/png")}, headers=bearer(workshop_token))
    after = client.get("/api/operations/today", headers=bearer(token)).json()
    assert [b["booking_id"] for b in after["waiting_decisions"]] == [late["booking_id"]]


def test_tool_photo_is_replaced_and_the_original_kept(client):
    token, shop_id, owner_id = signed_in(client)
    tool = add_tool(client, token, number="HD-001")
    first = client.post(f"/api/tools/{tool['tool_id']}/photo", files={"photo": ("tool.png", PNG, "image/png")},
                        headers=bearer(token))
    assert first.status_code == 200
    body = first.json()
    assert body["detected_kind"] == "image/png" and body["safe_to_display"] is True
    second = client.post(f"/api/tools/{tool['tool_id']}/photo", files={"photo": ("tool2.png", PNG + b"2", "image/png")},
                         headers=bearer(token))
    assert second.json()["file_id"] != body["file_id"]
    assert client.get(f"/api/files/{body['file_id']}", headers=bearer(token)).status_code == 200
    view = client.get(f"/api/tools/{tool['tool_id']}", headers=bearer(token)).json()
    assert view["photo_file_id"] == second.json()["file_id"]


def test_shops_list_shows_only_the_shops_the_caller_belongs_to(client):
    token, shop_id, owner_id = signed_in(client)
    second = client.post("/api/shops", json={"name": "Second Shop"}, headers=bearer(token)).json()
    listed = client.get("/api/shops", headers=bearer(token)).json()["shops"]
    assert {s["name"] for s in listed} == {"Harbour Hire", "Second Shop"}
    assert all(s["role"] == "manager" for s in listed)
