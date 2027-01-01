"""The walk's own chain, called the way the page calls it, with the figures and words the page then shows."""

from __future__ import annotations

import io

from conftest import OWNER, bearer, bootstrap, day, login

PNG = b"\x89PNG\r\n\x1a\nphoto"


def _page_text_of_booking(view: dict) -> str:
    """The words the page prints for a hire, built from the reply fields of GET /api/bookings/{booking_id}."""
    parts = [
        view["state"], view["customer_name"], "tool " + str(view["tool_number"]), view["from_date"], view["to_date"],
        "daily price " + view["daily_price"], "deposit " + view["deposit"], "hire charge " + view["hire_charge"],
        "handed out: " + str(view["handed_out_at"] or "not yet"), "condition: " + str(view["hand_out_condition"] or ""),
        "returned on: " + str(view["returned_on"] or "not yet"),
        "condition: " + str(view["return_condition"] or ""),
        "late days " + str(view["late_days"]), "late fee " + view["late_fee_amount"] + " (" + view["late_fee_state"] + ")",
        "damage " + view["damage_total"], "deposit applied " + view["deposit_applied"],
        "deposit returned " + view["deposit_returned"],
        "shortfall " + view["shortfall_owed"] + " (" + view["shortfall_state"] + ")",
        "deposit " + view["deposit_state"],
        "agreement" if view["agreement_document_id"] else "no agreement",
        "return receipt" if view["receipt_document_id"] else "no receipt",
    ]
    return " · ".join(parts)


def test_the_walk_holds_end_to_end_in_the_order_the_page_does_it(client):
    boot = bootstrap(client)
    pair = login(client, OWNER["email"], OWNER["password"])
    alex = pair["access_token"]
    me = client.get("/api/me", headers=bearer(alex)).json()
    assert me["name"] == "Alex Owner" and me["role"] == "manager" and me["shop_name"] == "Harbour Hire"
    # staff added
    for name, email, password, role in [("Casey Counter", "casey@example.com", "Casey-Counter-2027!", "counter"),
                                        ("Wendy Workshop", "wendy@example.com", "Wendy-Workshop-2027!", "workshop")]:
        made = client.post("/api/staff", json={"name": name, "email": email, "password": password, "role": role},
                           headers=bearer(alex))
        assert made.status_code == 200, made.text
    staff = client.get("/api/staff", headers=bearer(alex)).json()["staff"]
    assert {"Casey Counter", "Wendy Workshop"} <= {s["name"] for s in staff}
    # tool added
    tool = client.post("/api/tools", json={"number": "HD-001", "daily_price": "45.00", "deposit": "100.00"},
                       headers=bearer(alex)).json()
    assert tool["number"] == "HD-001" and tool["daily_price"] == "45.00"
    # counter signs in and adds the customer
    casey_token = login(client, "casey@example.com", "Casey-Counter-2027!")["access_token"]
    counter_me = client.get("/api/me", headers=bearer(casey_token)).json()
    assert counter_me["name"] == "Casey Counter" and counter_me["role"] == "counter"
    customer = client.post("/api/customers", data={"name": "Jamie Customer", "phone": "0400111222",
                                                   "email": "jamie@example.com"},
                           files={"id_photo": ("id-photo.png", PNG, "image/png")},
                           headers=bearer(casey_token)).json()
    assert customer["name"] == "Jamie Customer"
    # the booking is made for the days the walk picks
    booking = client.post("/api/bookings", json={"customer_id": customer["customer_id"], "tool_id": tool["tool_id"],
                                                 "from_date": day(-4), "to_date": day(-3)},
                          headers=bearer(casey_token)).json()
    bid = booking["booking_id"]
    view = client.get(f"/api/bookings/{bid}", headers=bearer(casey_token)).json()
    assert view["state"] == "booked" and "Jamie Customer" in _page_text_of_booking(view)
    # deposit taken
    taken = client.post(f"/api/bookings/{bid}/deposit", json={"amount": "100.00"}, headers=bearer(casey_token))
    assert taken.status_code == 200
    assert "deposit held" in _page_text_of_booking(client.get(f"/api/bookings/{bid}", headers=bearer(casey_token)).json())
    # tool handed out
    handed = client.post(f"/api/bookings/{bid}/hand-out", data={"condition": "Clean, no visible damage"},
                         files={"photo": ("hand-out.png", PNG, "image/png")}, headers=bearer(casey_token)).json()
    text = _page_text_of_booking(client.get(f"/api/bookings/{bid}", headers=bearer(casey_token)).json())
    assert "handed_out" in text and "agreement" in text
    # tool returned today, three late days at the booking's price
    returned = client.post(f"/api/bookings/{bid}/return",
                           data={"returned_on": day(0), "condition": "Returned with scratches"},
                           files={"photo": ("return.png", PNG, "image/png")}, headers=bearer(casey_token)).json()
    text = _page_text_of_booking(client.get(f"/api/bookings/{bid}", headers=bearer(casey_token)).json())
    assert "returned" in text and "late days 3" in text
    # workshop signs in and writes the damage
    wendy = login(client, "wendy@example.com", "Wendy-Workshop-2027!")["access_token"]
    assert client.get("/api/me", headers=bearer(wendy)).json()["role"] == "workshop"
    charge = client.post(f"/api/bookings/{bid}/damage-charges",
                         data={"description": "Cracked housing", "cost": "80.00"},
                         files={"photo": ("damage.png", PNG, "image/png")}, headers=bearer(wendy)).json()
    did = charge["damage_charge_id"]
    assert charge["state"] == "pending_approval" and charge["description"] == "Cracked housing"
    # the manager comes back to the page and sees the charge waiting
    assert client.get(f"/api/bookings/{bid}/damage-charges", headers=bearer(alex)).json()["damage_charges"][0]["state"] == "pending_approval"
    approved = client.post(f"/api/damage-charges/{did}/approve", json={"approved_cost": "80.00"}, headers=bearer(alex))
    assert approved.status_code == 200 and approved.json()["state"] == "approved"
    # the deposit is settled: closed, with the shortfall the page shows
    settled = client.post(f"/api/bookings/{bid}/settle", headers=bearer(casey_token))
    assert settled.status_code == 200
    text = _page_text_of_booking(client.get(f"/api/bookings/{bid}", headers=bearer(alex)).json())
    assert "closed" in text and "shortfall 115.00" in text
    # the daily price is put right on the closed hire: the late fee follows it
    fixed = client.post(f"/api/bookings/{bid}/corrections",
                        json={"field_name": "daily_price", "old_value": "45.00", "new_value": "40.00",
                              "reason": "Daily price entered wrong"}, headers=bearer(alex))
    assert fixed.status_code == 200, fixed.text
    text = _page_text_of_booking(client.get(f"/api/bookings/{bid}", headers=bearer(alex)).json())
    assert "closed" in text and "late fee 120.00" in text and "shortfall 100.00" in text
    # a corrected receipt is issued and the hire still shows its receipt
    receipt = client.post(f"/api/bookings/{bid}/documents", json={"document_type": "corrected_return_receipt"},
                          headers=bearer(alex))
    assert receipt.status_code == 200 and "return receipt" in _page_text_of_booking(
        client.get(f"/api/bookings/{bid}", headers=bearer(alex)).json())
    # the hire's start day is put right, then its booked-to day
    start_fixed = client.post(f"/api/bookings/{bid}/corrections",
                              json={"field_name": "from_date", "old_value": day(-4), "new_value": day(-5),
                                    "reason": "Hire started a day earlier"}, headers=bearer(alex))
    assert start_fixed.status_code == 200, start_fixed.text
    end_fixed = client.post(f"/api/bookings/{bid}/corrections",
                            json={"field_name": "to_date", "old_value": day(-3), "new_value": day(-2),
                                  "reason": "Booked to date corrected"}, headers=bearer(alex))
    assert end_fixed.status_code == 200, end_fixed.text
    view = client.get(f"/api/bookings/{bid}", headers=bearer(alex)).json()
    assert view["from_date"] == day(-5) and view["to_date"] == day(-2) and view["late_days"] == 2
    # the damage cost is put right: reapproval_required, then the new cost is approved
    cost_fixed = client.post(f"/api/damage-charges/{did}/correct-cost",
                             json={"old_cost": "80.00", "new_cost": "60.00", "reason": "Overcharged"},
                             headers=bearer(alex))
    assert cost_fixed.status_code == 200 and cost_fixed.json()["state"] == "reapproval_required"
    new_cost = client.post(f"/api/damage-charges/{did}/approve", json={"approved_cost": "60.00"}, headers=bearer(alex))
    assert new_cost.status_code == 200 and new_cost.json()["approved_cost"] == "60.00"
    # the last manager is not demoted
    last = client.post(f"/api/staff/{boot['user_id']}/role", json={"role": "counter"}, headers=bearer(alex))
    assert last.status_code == 409 and "last manager" in last.json()["detail"]
    # free tools for the days the walk picks
    free = client.get(f"/api/tools/free?from_date={day(30)}&to_date={day(31)}", headers=bearer(alex))
    assert free.status_code == 200 and any(t["number"] == "HD-001" for t in free.json()["tools"])
    # the monthly report is written
    report = client.get(f"/api/reports/monthly?within_month={day(0)[:7]}-01", headers=bearer(alex))
    assert report.status_code == 200
    body = report.json()
    assert body["row_count"] == 1 and body["xlsx_file_id"] and body["csv_file_id"]
    xlsx = client.get(f"/api/files/{body['xlsx_file_id']}", headers=bearer(alex))
    assert xlsx.status_code == 200 and xlsx.content[:2] == b"PK"
    import openpyxl
    workbook = openpyxl.load_workbook(io.BytesIO(xlsx.content))
    rows = [[cell.value for cell in row] for sheet in workbook.worksheets for row in sheet.iter_rows()]
    row = next(r for r in rows if r and r[0] == "Jamie Customer")
    # 4 days at 40.00 = 160.00 hire charge, 2 late days = 80.00, damage 60.00: the corrected figures
    assert 160.0 in row and 80.0 in row and 60.0 in row
    # the shop assistant answers from the records and says it does not know when it cannot
    known = client.post("/api/chat", json={"question": "Where is tool HD-001 and who has it?"}, headers=bearer(alex)).json()
    assert known["known"] is True and "HD-001" in known["answer"] and known["citations"]
    unknown = client.post("/api/chat", json={"question": "What is the weather in Hobart?"}, headers=bearer(alex)).json()
    assert unknown["known"] is False and "I do not know" in unknown["answer"] and unknown["suggestions"]
    # the audit chain shows and verifies
    audit = client.get("/api/audit", headers=bearer(alex))
    assert audit.status_code == 200 and audit.json()["count"] > 0
    verified = client.get("/api/audit/verify", headers=bearer(alex)).json()
    assert verified["verified"] is True
    # a message is sent to a staff member's held e-mail and its state is shown as it is
    sent = client.post("/api/notifications/send", json={"staff_id": counter_me["user_id"], "kind": "test_message"},
                       headers=bearer(alex))
    assert sent.status_code == 200 and sent.json()["notice_id"] and sent.json()["status"]
    # signing out ends the sign-in and clears what the last person saw
    client.cookies.clear()
    assert client.post("/api/auth/logout", headers=bearer(alex)).status_code == 200
    assert client.get("/api/bookings", headers=bearer(alex)).status_code == 401
