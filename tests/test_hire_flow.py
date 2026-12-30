"""Booking, deposit, hand-out, return, condition, damage approval, waiver
approval at zero late net, settlement, close, owed payment, notice state,
documents, public links and exact money."""

from __future__ import annotations

import re
from datetime import timedelta

from conftest import (
    add_staff, auth, book_tool, days, hand_out, make_customer, make_tool, open_shop,
    record_deposit, returned_hire, today,
)


def test_full_hire_flow_damage_settlement_close_owed_and_documents(client):
    shop = open_shop(client)
    H = shop["headers"]
    customer = make_customer(client, H)
    tool = make_tool(client, H, number="T-114", daily_price="50.00", deposit="300.00")
    booking = book_tool(client, H, customer["customer_id"], tool["tool_id"], from_date=days(0), to_date=days(4))
    assert booking["reference"] == "BK-0001" and booking["status"] == "booked"
    assert booking["daily_price"] == "50.00" and booking["deposit_due"] == "300.00"

    # No hand-out before the deposit is taken.
    blocked = client.post(f"/api/bookings/{booking['booking_id']}/hand-out", data={"condition_note": "ok"}, files={"photo": ("h.png", b"sample", "image/png")}, headers=H)
    assert blocked.status_code == 409 and "deposit" in blocked.text.lower()

    dep = record_deposit(client, H, booking["booking_id"], "300.00")
    assert dep["deposit_taken_amount"] == "300.00" and dep["currency"] == "AED"
    board = client.get("/api/board", headers=H).json()
    assert board["counts"]["hand_outs_today"] == 1
    assert board["hand_outs_today"][0]["deposit_taken"] is True and board["hand_outs_today"][0]["can_hand_out"] is True

    hire = hand_out(client, H, booking["booking_id"])
    hid = hire["hire_id"]
    assert hire["reference"] == "HR-0001" and hire["status"] == "out"
    assert hire["hand_out_date"] == days(0) and hire["due_date"] == days(4)
    assert hire["daily_price"] == "50.00" and hire["deposit_taken_amount"] == "300.00"
    assert hire["agreement_document_id"] and hire["notification_state"] in ("failed", "waiting", "none")
    assert hire["booking_id"] == booking["booking_id"]

    # The hire read carries both conditions with their photo file ids.
    h = client.get(f"/api/hires/{hid}", headers=H).json()
    assert h["hand_out_condition"] == "Flawless, tested at counter"
    assert h["hand_out_photo_file_id"]
    assert h["hire_days"] == 5 and h["hire_net"] == "250.00" and h["hire_vat"] == "12.50" and h["hire_total"] == "262.50"
    assert h["late_days"] == 0

    # Agreement PDF is served whole as application/pdf.
    agreement = client.get(f"/api/hires/{hid}/agreement", headers=H)
    assert agreement.status_code == 200 and agreement.headers["content-type"].startswith("application/pdf")
    assert agreement.content.startswith(b"%PDF")
    # Receipt refused while open.
    assert client.get(f"/api/hires/{hid}/receipt", headers=H).status_code == 409

    r = client.post(f"/api/hires/{hid}/return", json={"return_date": days(0), "note": "Returned at counter"}, headers=H)
    assert r.status_code == 200 and r.json()["status"] == "awaiting_check"
    # Settle refused before the return condition is recorded.
    assert client.post(f"/api/hires/{hid}/settle", headers=H).status_code == 409
    c = client.post(f"/api/hires/{hid}/condition", data={"condition_note": "Scratched casing, otherwise working"}, files={"photo": ("r.png", b"sample-return-photo", "image/png")}, headers=H)
    assert c.status_code == 200 and c.json()["status"] == "returned" and c.json()["return_photo_file_id"]

    damage = client.post(f"/api/hires/{hid}/damages", data={"description": "Dented casing", "cost_aed": "400.00"}, files={"photo": ("d.png", b"sample-damage-photo", "image/png")}, headers=H)
    assert damage.status_code == 201, damage.text
    dmg = damage.json()
    assert dmg["status"] == "pending" and dmg["cost_aed"] == "400.00"
    # A pending damage blocks settling and closing; it charges nothing yet.
    assert client.post(f"/api/hires/{hid}/settle", headers=H).status_code == 409
    before = client.get(f"/api/hires/{hid}", headers=H).json()
    assert before["damage_total"] == "0.00"
    # Manager wrote it himself, so in a one-manager shop he approves as one and the same person.
    approved = client.post(f"/api/damages/{dmg['damage_id']}/approve", json={"note": "Approved at counter"}, headers=H)
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved" and approved.json()["self_approved"] is True
    assert approved.json()["charged_amount"] == "400.00"
    # Double approval is refused and charges once.
    assert client.post(f"/api/damages/{dmg['damage_id']}/approve", json={}, headers=H).status_code == 409

    settled = client.post(f"/api/hires/{hid}/settle", headers=H)
    assert settled.status_code == 200, settled.text
    s = settled.json()
    assert s["hire_net"] == "250.00" and s["hire_vat"] == "12.50" and s["hire_total"] == "262.50"
    assert s["late_fee_total"] == "0.00" and s["damage_total"] == "400.00"
    assert s["total_charges"] == "662.50"
    assert s["deposit_taken_amount"] == "300.00" and s["deposit_refunded_amount"] == "0.00"
    assert s["owed_amount"] == "362.50" and s["currency"] == "AED"
    assert "does not hold or move money" in s["money_note"]
    # A second settlement is refused and shows the first return.
    second = client.post(f"/api/hires/{hid}/settle", headers=H)
    assert second.status_code == 409 and "already returned once" in second.text

    closed = client.post(f"/api/hires/{hid}/close", headers=H)
    assert closed.status_code == 200, closed.text
    cbody = closed.json()
    assert cbody["status"] == "closed" and cbody["receipt_document_id"] and cbody["owed_amount"] == "362.50"
    h2 = client.get(f"/api/hires/{hid}", headers=H).json()
    assert h2["status"] == "closed" and h2["closed_at"]
    assert h2["return_condition"] == "Scratched casing, otherwise working" and h2["return_photo_file_id"]
    listing = client.get("/api/hires", headers=H).json()
    assert listing["count"] == 1 and listing["hires"][0]["status"] == "closed"
    receipt = client.get(f"/api/hires/{hid}/receipt", headers=H)
    assert receipt.status_code == 200 and receipt.content.startswith(b"%PDF")

    # A closed hire takes no new work.
    assert client.post(f"/api/hires/{hid}/return", json={"return_date": days(0)}, headers=H).status_code == 409
    assert client.post(f"/api/hires/{hid}/condition", data={"condition_note": "again"}, files={"photo": ("x.png", b"x", "image/png")}, headers=H).status_code == 409
    assert client.post(f"/api/hires/{hid}/damages", data={"description": "late", "cost_aed": "10.00"}, files={"photo": ("x.png", b"x", "image/png")}, headers=H).status_code == 409
    assert client.patch(f"/api/damages/{dmg['damage_id']}/cost", json={"cost_aed": "1.00", "reason": "x"}, headers=H).status_code == 409

    # Owed payment: part then the exact last part; overpayment refused.
    over = client.post(f"/api/hires/{hid}/owed-payments", json={"amount": "363.00"}, headers=H)
    assert over.status_code == 422
    part = client.post(f"/api/hires/{hid}/owed-payments", json={"amount": "62.50", "note": "Counter receipt"}, headers=H)
    assert part.status_code == 200 and part.json()["owed_remaining"] == "300.00"
    rest = client.post(f"/api/hires/{hid}/owed-payments", json={"amount": "300.00"}, headers=H)
    assert rest.status_code == 200 and rest.json()["owed_remaining"] == "0.00"
    assert client.post(f"/api/hires/{hid}/owed-payments", json={"amount": "1.00"}, headers=H).status_code == 409
    # The closed figures never changed.
    h3 = client.get(f"/api/hires/{hid}", headers=H).json()
    assert h3["total_charges"] == "662.50" and h3["owed_amount"] == "362.50" and h3["owed_remaining"] == "0.00"


def test_deposit_refund_once_and_no_clawback_after_correction(client):
    shop = open_shop(client)
    H = shop["headers"]
    info = returned_hire(client, H, tool_number="T-200", daily_price="40.00", deposit="300.00", to_date=days(2))
    hid = info["hire"]["hire_id"]
    settled = client.post(f"/api/hires/{hid}/settle", headers=H)
    assert settled.status_code == 200, settled.text
    # 3 days * 40 = 120 net, 6.00 VAT, total 126.00; deposit 300 -> refund 174.00.
    s = settled.json()
    assert s["hire_net"] == "120.00" and s["hire_vat"] == "6.00" and s["hire_total"] == "126.00"
    assert s["deposit_refunded_amount"] == "174.00" and s["owed_amount"] == "0.00"
    assert client.get(f"/api/hires/{hid}", headers=H).json()["hire_days"] == 3
    assert client.post(f"/api/hires/{hid}/close", headers=H).status_code == 200
    # A second request to give the deposit back is refused with the first return shown.
    again = client.post(f"/api/hires/{hid}/settle", headers=H)
    assert again.status_code == 409 and "174.00" in again.text
    # Correct daily_price after close: the refund already given is never taken back; the increase becomes owed.
    corr = client.post(f"/api/hires/{hid}/corrections", json={"field": "daily_price", "new_amount": "60.00", "reason": "Rate was 60, not 40"}, headers=H)
    assert corr.status_code == 201, corr.text
    assert corr.json()["old_value"] == "40.00" and corr.json()["new_value"] == "60.00" and corr.json()["status"] == "effective"
    h = client.get(f"/api/hires/{hid}", headers=H).json()
    assert h["daily_price"] == "60.00"
    assert h["hire_net"] == "180.00" and h["hire_vat"] == "9.00" and h["hire_total"] == "189.00"
    assert h["deposit_refunded_amount"] == "174.00"
    # charges 189 - deposit 300 + refunded 174 = 63 owed, never clawed back from the refund.
    assert h["owed_amount"] == "63.00"
    # The receipt was reissued; the old version stays kept as superseded and only the latest counts.
    from app import db

    docs = db.get_db().read("documents", {"shop_id": shop["shop_id"], "hire_id": hid, "doc_type": "receipt"}, order="id")
    assert len(docs) >= 2
    assert sum(1 for d in docs if d["status"] == "current") == 1 and docs[0]["status"] == "superseded"
    receipt = client.get(f"/api/hires/{hid}/receipt", headers=H)
    assert receipt.status_code == 200 and receipt.headers.get("X-Document-Id") == docs[-1]["document_id"]


def test_hand_out_blocked_without_id_photo_names_customer_and_board_matches(client):
    shop = open_shop(client)
    H = shop["headers"]
    customer = make_customer(client, H, name="Nour NoPhoto", with_photo=False)
    tool = make_tool(client, H, number="T-300")
    booking = book_tool(client, H, customer["customer_id"], tool["tool_id"])
    record_deposit(client, H, booking["booking_id"])
    board = client.get("/api/board", headers=H).json()
    item = board["hand_outs_today"][0]
    assert item["id_photo_on_file"] is False and item["can_hand_out"] is False
    assert "Nour NoPhoto" in item["block_reason"]
    refused = client.post(f"/api/bookings/{booking['booking_id']}/hand-out", data={"condition_note": "ok"}, files={"photo": ("h.png", b"sample", "image/png")}, headers=H)
    assert refused.status_code == 409
    assert refused.json()["detail"] == item["block_reason"]
    # Uploading an ID photo (any stored bytes count) unblocks the hand-out.
    up = client.post(f"/api/customers/{customer['customer_id']}/id-photos", files={"photo": ("id2.png", b"sample-new-id-file", "image/png")}, headers=H)
    assert up.status_code == 200 and up.json()["file_id"]
    h = hand_out(client, H, booking["booking_id"])
    assert h["status"] == "out"
    # The earlier ID photo file is kept and never overwritten.
    cust = client.get(f"/api/customers/{customer['customer_id']}", headers=H).json()
    assert len(cust["id_photos"]) == 1 and cust["has_id_photo"] is True


def test_double_hand_out_refused_and_booking_twice_makes_one(client):
    shop = open_shop(client)
    H = shop["headers"]
    customer = make_customer(client, H)
    tool = make_tool(client, H, number="T-301")
    first = book_tool(client, H, customer["customer_id"], tool["tool_id"], from_date=days(0), to_date=days(3))
    again = client.post("/api/bookings", json={"customer_id": customer["customer_id"], "tool_id": tool["tool_id"], "from_date": days(0), "to_date": days(3)}, headers=H)
    assert again.status_code == 201 and again.json()["booking_id"] == first["booking_id"]
    assert client.get("/api/bookings", headers=H).json()["count"] == 1
    record_deposit(client, H, first["booking_id"])
    hire = hand_out(client, H, first["booking_id"])
    second = client.post(f"/api/bookings/{first['booking_id']}/hand-out", data={"condition_note": "again"}, files={"photo": ("h.png", b"sample", "image/png")}, headers=H)
    assert second.status_code == 409 and "already handed out" in second.text and hire["hire_id"] in second.text
    assert client.get("/api/hires", headers=H).json()["count"] == 1


def test_waiver_unapproved_never_applies_and_zero_late_net_applies_zero(client):
    shop = open_shop(client)
    H = shop["headers"]
    info = returned_hire(client, H, tool_number="T-302", daily_price="50.00", deposit="300.00", to_date=days(2))
    hid = info["hire"]["hire_id"]
    req = client.post(f"/api/hires/{hid}/waiver-requests", json={"waived_amount": "25.00", "reason": "Goodwill for traffic delay"}, headers=H)
    assert req.status_code == 201, req.text
    wid = req.json()["waiver_id"]
    # Pending waiver blocks settle and is never applied before approval.
    assert client.post(f"/api/hires/{hid}/settle", headers=H).status_code == 409
    h = client.get(f"/api/hires/{hid}", headers=H).json()
    assert h["waived_amount"] == "0.00"
    # Manager approves (one-manager shop: same person recorded); late net is 0 so applied is 0.00.
    appr = client.post(f"/api/waivers/{wid}/approve", headers=H)
    assert appr.status_code == 200, appr.text
    assert appr.json()["status"] == "approved" and appr.json()["applied_amount"] == "0.00"
    assert appr.json()["self_approved"] is True
    assert client.post(f"/api/waivers/{wid}/approve", headers=H).status_code == 409
    settled = client.post(f"/api/hires/{hid}/settle", headers=H)
    assert settled.status_code == 200, settled.text
    assert settled.json()["waived_amount"] == "0.00" and settled.json()["late_fee_total"] == "0.00"
    waivers = client.get(f"/api/hires/{hid}/waivers", headers=H).json()
    assert waivers["count"] == 1 and waivers["waivers"][0]["applied_amount"] == "0.00"
    # Waiver approval is refused once settled.
    new_req = client.post(f"/api/hires/{hid}/waiver-requests", json={"waived_amount": "5.00", "reason": "late"}, headers=H)
    assert new_req.status_code == 409


def test_late_fee_and_approved_waiver_capped_at_late_net(client, monkeypatch):
    from app import clock

    shop = open_shop(client)
    H = shop["headers"]
    customer = make_customer(client, H, name="Late Larry")
    tool = make_tool(client, H, number="T-303", daily_price="50.00", deposit="300.00")
    booking = book_tool(client, H, customer["customer_id"], tool["tool_id"], from_date=days(0), to_date=days(1))
    record_deposit(client, H, booking["booking_id"])
    hire = hand_out(client, H, booking["booking_id"])
    hid = hire["hire_id"]
    real_today = clock.today()
    later = real_today + timedelta(days=3)
    monkeypatch.setattr(clock, "today", lambda: later)
    # Due today+1, returned today+3 -> 2 late days at 50.00.
    r = client.post(f"/api/hires/{hid}/return", json={"return_date": later.isoformat(), "note": "late"}, headers=H)
    assert r.status_code == 200, r.text
    assert client.post(f"/api/hires/{hid}/condition", data={"condition_note": "fine"}, files={"photo": ("r.png", b"sample-return-photo", "image/png")}, headers=H).status_code == 200
    h = client.get(f"/api/hires/{hid}", headers=H).json()
    assert h["late_days"] == 2 and h["late_fee_net"] == "100.00" and h["late_fee_vat"] == "5.00" and h["late_fee_total"] == "105.00"
    # Request a waiver of 130.00: only the late net (100.00) can be applied.
    req = client.post(f"/api/hires/{hid}/waiver-requests", json={"waived_amount": "130.00", "reason": "Goodwill"}, headers=H)
    assert req.status_code == 201 and req.json()["status"] == "pending"
    wid = req.json()["waiver_id"]
    assert client.post(f"/api/hires/{hid}/settle", headers=H).status_code == 409  # undecided waiver blocks settle
    appr = client.post(f"/api/waivers/{wid}/approve", headers=H)
    assert appr.status_code == 200 and appr.json()["applied_amount"] == "100.00"
    settled = client.post(f"/api/hires/{hid}/settle", headers=H)
    assert settled.status_code == 200, settled.text
    s = settled.json()
    assert s["late_fee_net"] == "100.00" and s["waived_amount"] == "100.00"
    # Hire: due day+1, hand-out day 0 -> 2 booked days = 100 net, 5 VAT; charges = 105 + (105-100) = 110.
    assert s["hire_total"] == "105.00" and s["total_charges"] == "110.00"
    assert s["deposit_refunded_amount"] == "190.00" and s["owed_amount"] == "0.00"
    # A refused waiver keeps the full fee.
    info = returned_hire(client, H, tool_number="T-304", daily_price="50.00", deposit="300.00", to_date=days(2))
    hid2 = info["hire"]["hire_id"]
    req2 = client.post(f"/api/hires/{hid2}/waiver-requests", json={"waived_amount": "10.00", "reason": "nope"}, headers=H)
    wid2 = req2.json()["waiver_id"]
    ref = client.post(f"/api/waivers/{wid2}/refuse", json={"reason": "Delay was within allowed period"}, headers=H)
    assert ref.status_code == 200 and ref.json()["status"] == "refused"
    assert client.post(f"/api/waivers/{wid2}/approve", headers=H).status_code == 409
    h2 = client.get(f"/api/hires/{hid2}", headers=H).json()
    assert h2["waived_amount"] == "0.00"


def test_hand_out_notice_state_no_address_blocks_nothing_and_notify_retry(client):
    shop = open_shop(client)
    H = shop["headers"]
    customer = make_customer(client, H, name="No Mail", email=None)
    tool = make_tool(client, H, number="T-305")
    booking = book_tool(client, H, customer["customer_id"], tool["tool_id"])
    record_deposit(client, H, booking["booking_id"])
    hire = hand_out(client, H, booking["booking_id"])
    assert hire["status"] == "out" and hire["notification_state"] == "none"
    n = client.post(f"/api/hires/{hire['hire_id']}/notify", headers=H)
    assert n.status_code == 200 and n.json()["notification_state"] == "none" and n.json()["sent"] is False

    customer2 = make_customer(client, H, name="Mail Mae", email="mae@example.com")
    tool2 = make_tool(client, H, number="T-306")
    booking2 = book_tool(client, H, customer2["customer_id"], tool2["tool_id"])
    record_deposit(client, H, booking2["booking_id"])
    hire2 = hand_out(client, H, booking2["booking_id"])
    assert hire2["notification_state"] in ("failed", "waiting")
    from app import db

    row = db.get_db().read("notification_outbox", {"shop_id": shop["shop_id"], "hire_id": hire2["hire_id"], "kind": "handout"}, order="id")[-1]
    assert row["recipient"] == "mae@example.com" and row["state"] in ("failed", "waiting")
    assert "mae@example.com" not in (row["message"] or "")  # the message carries no raw address
    assert "/public/documents/" in row["message"]
    n2 = client.post(f"/api/hires/{hire2['hire_id']}/notify", headers=H)
    assert n2.status_code == 200 and n2.json()["notification_state"] in ("failed", "waiting") and n2.json()["error"]
    # Never sends a free destination: the message goes only to the held address.
    assert row["recipient"] == customer2["email"]


def test_public_document_token_is_one_use_and_expires(client):
    shop = open_shop(client)
    H = shop["headers"]
    customer = make_customer(client, H, name="Token Tom", email="tom@example.com")
    tool = make_tool(client, H, number="T-307")
    booking = book_tool(client, H, customer["customer_id"], tool["tool_id"])
    record_deposit(client, H, booking["booking_id"])
    hire = hand_out(client, H, booking["booking_id"])
    from app import db

    row = db.get_db().read("notification_outbox", {"shop_id": shop["shop_id"], "hire_id": hire["hire_id"], "kind": "handout"}, order="id")[-1]
    match = re.search(r"/public/documents/([A-Za-z0-9_\-]+)", row["message"])
    assert match, row["message"]
    token = match.group(1)
    # Made-up token refused.
    assert client.get("/public/documents/made-up-public-token").status_code == 404
    first = client.get(f"/public/documents/{token}")
    assert first.status_code == 200 and first.headers["content-type"].startswith("application/pdf") and first.content.startswith(b"%PDF")
    # Consumed after the file was served: the second open is refused.
    second = client.get(f"/public/documents/{token}")
    assert second.status_code == 410
    # Another token expired is refused.
    tool2 = make_tool(client, H, number="T-308")
    booking2 = book_tool(client, H, customer["customer_id"], tool2["tool_id"], from_date=days(5), to_date=days(6))
    record_deposit(client, H, booking2["booking_id"])
    hire2 = hand_out(client, H, booking2["booking_id"])
    row2 = db.get_db().read("notification_outbox", {"shop_id": shop["shop_id"], "hire_id": hire2["hire_id"], "kind": "handout"}, order="id")[-1]
    token2 = re.search(r"/public/documents/([A-Za-z0-9_\-]+)", row2["message"]).group(1)
    from datetime import timedelta

    from app import clock

    db.get_db().update("public_document_tokens", {"expires_at": clock.now_utc() - timedelta(days=1)}, {"shop_id": shop["shop_id"], "hire_id": hire2["hire_id"]})
    assert client.get(f"/public/documents/{token2}").status_code == 410
    # No token is ever returned in any reply.
    assert token not in str(client.get(f"/api/hires/{hire['hire_id']}", headers=H).json())


def test_monthly_report_and_export_with_formula_escaping(client):
    shop = open_shop(client)
    H = shop["headers"]
    info = returned_hire(client, H, tool_number="T-400", daily_price="50.00", deposit="300.00", customer_name="=SUM(A1:A2)", to_date=days(2))
    hid = info["hire"]["hire_id"]
    assert client.post(f"/api/hires/{hid}/settle", headers=H).status_code == 200
    assert client.post(f"/api/hires/{hid}/close", headers=H).status_code == 200
    month = client.get("/api/board", headers=H).json()["date"][:7]
    rep = client.post("/api/reports/monthly", json={"format": "xlsx", "month": month}, headers=H)
    assert rep.status_code == 200, rep.text
    rbody = rep.json()
    assert rbody["file_name"].endswith(".xlsx") and rbody["sha256"] and rbody["content_type"].endswith("spreadsheetml.sheet")
    dl = client.get(rbody["download_url"].replace("http://localhost:8000", ""), headers=H)
    assert dl.status_code == 200 and len(dl.content) > 1000
    # The same month twice from the same records gives the same figures.
    rep_again = client.post("/api/reports/monthly", json={"format": "xlsx", "month": month}, headers=H)
    assert rep_again.status_code == 200
    dl_again = client.get(rep_again.json()["download_url"], headers=H)
    from io import BytesIO as _BytesIO
    from openpyxl import load_workbook as _load_workbook
    wb_first = _load_workbook(_BytesIO(dl.content))
    wb_second = _load_workbook(_BytesIO(dl_again.content))
    def _sheet_values(wb):
        return [[cell.value for cell in row] for ws in wb.worksheets for row in ws.iter_rows()]
    assert _sheet_values(wb_first) == _sheet_values(wb_second)
    # PDF monthly report also whole.
    rep_pdf = client.post("/api/reports/monthly", json={"format": "pdf", "month": month}, headers=H)
    assert rep_pdf.status_code == 200 and rep_pdf.json()["content_type"] == "application/pdf"
    pdf_dl = client.get(rep_pdf.json()["download_url"], headers=H)
    assert pdf_dl.content.startswith(b"%PDF")
    # Monthly numbers stay numbers in the spreadsheet.
    from io import BytesIO

    from openpyxl import load_workbook

    wb = load_workbook(BytesIO(dl.content))
    values = [cell.value for ws in wb.worksheets for row in ws.iter_rows() for cell in row if cell.value is not None]
    assert any(isinstance(v, (int, float)) for v in values)
    assert "=SUM(A1:A2)" not in [str(v) for v in values]
    # CSV export escapes a cell that starts with a formula character.
    exp = client.post("/api/exports/data", json={"format": "csv"}, headers=H)
    assert exp.status_code == 200, exp.text
    csv_dl = client.get(f"/api/documents/{exp.json()['document_id']}/download", headers=H)
    assert csv_dl.status_code == 200
    text = csv_dl.content.decode("utf-8")
    assert "'=SUM(A1:A2)" in text and "\n=SUM(A1:A2)" not in text
    # Invalid format and month refused naming the field.
    assert client.post("/api/reports/monthly", json={"format": "docx"}, headers=H).status_code == 422
    assert client.post("/api/reports/monthly", json={"format": "pdf", "month": "2026-13"}, headers=H).status_code == 422
    assert client.post("/api/exports/data", json={"format": "xlsx"}, headers=H).status_code == 422


def test_owed_write_off_by_manager_only(client):
    shop = open_shop(client)
    H = shop["headers"]
    counter = add_staff(client, H)
    info = returned_hire(client, H, tool_number="T-401", daily_price="100.00", deposit="100.00", to_date=days(4))
    hid = info["hire"]["hire_id"]
    assert client.post(f"/api/hires/{hid}/settle", headers=H).status_code == 200
    assert client.post(f"/api/hires/{hid}/close", headers=H).status_code == 200
    # 5 days * 100 = 500 net, 25 VAT = 525 total; deposit 100 -> owed 425.
    h = client.get(f"/api/hires/{hid}", headers=H).json()
    assert h["owed_amount"] == "425.00" and h["owed_remaining"] == "425.00"
    assert client.post(f"/api/hires/{hid}/owed-write-off", json={"reason": "x"}, headers=counter["headers"]).status_code == 403
    wo = client.post(f"/api/hires/{hid}/owed-write-off", json={"reason": "Uncollectable small balance"}, headers=H)
    assert wo.status_code == 200 and wo.json()["written_off_amount"] == "425.00" and wo.json()["owed_remaining"] == "0.00"
    assert client.post(f"/api/hires/{hid}/owed-write-off", json={"reason": "again"}, headers=H).status_code == 409
    # Closed figures unchanged.
    h2 = client.get(f"/api/hires/{hid}", headers=H).json()
    assert h2["owed_amount"] == "425.00" and h2["owed_remaining"] == "0.00"


def test_hand_out_notification_really_delivered_by_smtp(client, monkeypatch):
    import importlib
    import socket
    import threading
    import time

    from factory_stamped.store_blocks import load

    class TinySMTP(threading.Thread):
        def __init__(self):
            super().__init__(daemon=True)
            self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.sock.bind(("127.0.0.1", 0))
            self.sock.listen(5)
            self.port = self.sock.getsockname()[1]
            self.messages = []
            self._stop = threading.Event()

        def run(self):
            self.sock.settimeout(0.2)
            while not self._stop.is_set():
                try:
                    conn, _ = self.sock.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break
                threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

        def _handle(self, conn):
            stream = conn.makefile("rb")
            conn.sendall(b"220 tiny smtp\r\n")
            in_data = False
            buf = []
            try:
                while True:
                    line = stream.readline()
                    if not line:
                        break
                    if in_data:
                        if line in (b".\r\n", b".\n"):
                            self.messages.append(b"".join(buf).decode("utf-8", "replace"))
                            in_data = False
                            buf = []
                            conn.sendall(b"250 OK\r\n")
                        else:
                            buf.append(line)
                        continue
                    cmd = line.decode("utf-8", "replace").strip().upper()
                    if cmd.startswith("EHLO") or cmd.startswith("HELO"):
                        conn.sendall(b"250-tiny\r\n250 OK\r\n")
                    elif cmd.startswith("MAIL FROM") or cmd.startswith("RCPT TO"):
                        conn.sendall(b"250 OK\r\n")
                    elif cmd == "DATA":
                        conn.sendall(b"354 End data with <CR><LF>.<CR><LF>\r\n")
                        in_data = True
                    elif cmd == "QUIT":
                        conn.sendall(b"221 Bye\r\n")
                        break
                    else:
                        conn.sendall(b"250 OK\r\n")
            finally:
                try:
                    stream.close()
                    conn.close()
                except Exception:
                    pass

        def stop(self):
            self._stop.set()
            try:
                self.sock.close()
            except Exception:
                pass

    server = TinySMTP()
    server.start()
    try:
        monkeypatch.setenv("EMAIL_PROVIDER", "smtp")
        monkeypatch.setenv("SMTP_HOST", "127.0.0.1")
        monkeypatch.setenv("SMTP_PORT", str(server.port))
        monkeypatch.setenv("SMTP_USER", "")
        monkeypatch.setenv("SMTP_PASS", "")
        monkeypatch.setenv("DEFAULT_FROM_EMAIL", "hiredesk@example.com")
        # The notification block reads its provider settings when its module loads; reload it for this environment.
        load("notification")
        module = importlib.import_module("cerebrum_store.app.blocks.notification")
        module.NotificationBlock.default_config = {
            **module.NotificationBlock.default_config,
            "sendgrid_api_key": "", "smtp_host": "127.0.0.1", "smtp_port": server.port,
            "smtp_user": "", "smtp_pass": "", "default_from_email": "hiredesk@example.com",
        }
        shop = open_shop(client)
        H = shop["headers"]
        customer = make_customer(client, H, name="Mail Mei", email="mei@example.com")
        tool = make_tool(client, H, number="T-921", daily_price="50.00", deposit="300.00")
        booking = book_tool(client, H, customer["customer_id"], tool["tool_id"])
        record_deposit(client, H, booking["booking_id"])
        hire = hand_out(client, H, booking["booking_id"])
        deadline = time.time() + 6
        while time.time() < deadline and not server.messages:
            time.sleep(0.05)
        assert server.messages, "no email was delivered to the SMTP server"
        message = server.messages[0]
        assert "mei@example.com" in message
        assert "T-921" in message and days(4) in message
        assert "does not hold or move money" in message
        assert "/public/documents/" in message
        state = hire["notification_state"]
        for _ in range(30):
            current = client.get(f"/api/hires/{hire['hire_id']}", headers=H).json()
            state = current["notification_state"]
            if state == "sent":
                break
            time.sleep(0.1)
        assert state == "sent"
        # A second notify does not send the same notice twice.
        count = len(server.messages)
        again = client.post(f"/api/hires/{hire['hire_id']}/notify", headers=H)
        assert again.status_code == 200 and again.json()["sent"] is True
        time.sleep(0.5)
        assert len(server.messages) == count
    finally:
        server.stop()


def test_tax_rate_setting_is_used_and_missing_names_the_setting(client, monkeypatch):
    monkeypatch.setenv("PLATFORM_TAX_RATE", "0.10")
    shop = open_shop(client)
    H = shop["headers"]
    customer = make_customer(client, H)
    tool = make_tool(client, H, number="T-930", daily_price="100.00", deposit="500.00")
    booking = book_tool(client, H, customer["customer_id"], tool["tool_id"], from_date=days(0), to_date=days(1))
    record_deposit(client, H, booking["booking_id"], "500.00")
    hire = hand_out(client, H, booking["booking_id"])
    h = client.get(f"/api/hires/{hire['hire_id']}", headers=H).json()
    # 2 days * 100 = 200 net; 10% VAT = 20.00.
    assert h["hire_net"] == "200.00" and h["hire_vat"] == "20.00" and h["hire_total"] == "220.00"
    # Unset falls back to the stated 5% default.
    monkeypatch.delenv("PLATFORM_TAX_RATE", raising=False)
    default = client.get(f"/api/hires/{hire['hire_id']}", headers=H)
    assert default.status_code == 200
    h_default = default.json()
    assert h_default["hire_net"] == "200.00" and h_default["hire_vat"] == "10.00" and h_default["hire_total"] == "210.00"
    # An unusable value names the setting and refuses with 503 rather than guessing a figure.
    monkeypatch.setenv("PLATFORM_TAX_RATE", "not-a-number")
    bad = client.get(f"/api/hires/{hire['hire_id']}", headers=H)
    assert bad.status_code == 503 and "PLATFORM_TAX_RATE" in bad.text


def test_stated_defaults_apply_when_country_currency_and_tax_are_unset(client, monkeypatch):
    monkeypatch.delenv("PLATFORM_COUNTRY", raising=False)
    monkeypatch.delenv("PLATFORM_CURRENCY", raising=False)
    monkeypatch.delenv("PLATFORM_TAX_RATE", raising=False)
    shop = open_shop(client)
    H = shop["headers"]
    tool = client.post("/api/tools", data={"number": "T-931", "daily_price": "80.00", "deposit": "200.00"}, headers=H)
    assert tool.status_code == 201, tool.text
    assert tool.json()["currency"] == "AED"
    customer = make_customer(client, H, name="Default Dana")
    booking = book_tool(client, H, customer["customer_id"], tool.json()["tool_id"], from_date=days(0), to_date=days(0))
    record_deposit(client, H, booking["booking_id"], "200.00")
    hire = hand_out(client, H, booking["booking_id"])
    h = client.get(f"/api/hires/{hire['hire_id']}", headers=H).json()
    # One booked day at 80.00 net; the stated 5% VAT is 4.00.
    assert h["hire_net"] == "80.00" and h["hire_vat"] == "4.00" and h["hire_total"] == "84.00"
    assert h["currency"] == "AED"


def test_evidence_on_approved_damage_supersedes_approval_and_charges_nothing_until_reapproved(client):
    shop = open_shop(client)
    H = shop["headers"]
    info = returned_hire(client, H, tool_number="T-510", daily_price="50.00", deposit="300.00", to_date=days(2))
    hid = info["hire"]["hire_id"]
    dmg = client.post(
        f"/api/hires/{hid}/damages",
        data={"description": "Dented casing", "cost_aed": "100.00"},
        files={"photo": ("d.png", b"sample-damage-photo", "image/png")},
        headers=H,
    )
    assert dmg.status_code == 201, dmg.text
    did = dmg.json()["damage_id"]
    approved = client.post(f"/api/damages/{did}/approve", json={"note": "Approved at counter"}, headers=H)
    assert approved.status_code == 200, approved.text
    assert client.get(f"/api/hires/{hid}", headers=H).json()["damage_total"] == "100.00"
    # Added evidence makes a new pending version and marks the old approval superseded.
    ev = client.post(
        f"/api/damages/{did}/evidence",
        data={"note": "Second close-up of dent"},
        files={"photo": ("e.png", b"sample-damage-extra", "image/png")},
        headers=H,
    )
    assert ev.status_code == 200, ev.text
    assert ev.json()["status"] == "pending" and ev.json()["version"] == 2
    h = client.get(f"/api/hires/{hid}", headers=H).json()
    assert h["damage_total"] == "0.00"
    assert client.post(f"/api/hires/{hid}/settle", headers=H).status_code == 409
    versions = client.get(f"/api/hires/{hid}/damages", headers=H).json()["damages"][0]["versions"]
    assert [v["version"] for v in versions] == [1, 2]
    assert versions[0]["status"] == "superseded" and versions[0]["approved_by"] == shop["user_id"]
    assert versions[1]["status"] == "pending"
    again = client.post(f"/api/damages/{did}/approve", json={"note": "Re-approved with new evidence"}, headers=H)
    assert again.status_code == 200 and again.json()["charged_amount"] == "100.00"
    assert client.get(f"/api/hires/{hid}", headers=H).json()["damage_total"] == "100.00"


def test_public_document_link_serves_latest_agreement_after_correction(client):
    shop = open_shop(client)
    H = shop["headers"]
    customer = make_customer(client, H, name="Token Latest", email="latest@example.com")
    tool = make_tool(client, H, number="T-309")
    booking = book_tool(client, H, customer["customer_id"], tool["tool_id"])
    record_deposit(client, H, booking["booking_id"])
    hire = hand_out(client, H, booking["booking_id"])
    from app import db

    row = db.get_db().read("notification_outbox", {"shop_id": shop["shop_id"], "hire_id": hire["hire_id"], "kind": "handout"}, order="id")[-1]
    token = re.search(r"/public/documents/([A-Za-z0-9_\-]+)", row["message"]).group(1)
    old_agreement = client.get(f"/api/hires/{hire['hire_id']}/agreement", headers=H)
    assert old_agreement.status_code == 200
    old_bytes = old_agreement.content
    # A correction re-issues the agreement; the customer link follows the latest current version.
    corr = client.post(
        f"/api/hires/{hire['hire_id']}/corrections",
        json={"field": "daily_price", "new_amount": "65.00", "reason": "Rate was 65, not 50"},
        headers=H,
    )
    assert corr.status_code == 201, corr.text
    new_agreement = client.get(f"/api/hires/{hire['hire_id']}/agreement", headers=H)
    assert new_agreement.status_code == 200 and new_agreement.content != old_bytes
    shared = client.get(f"/public/documents/{token}")
    assert shared.status_code == 200
    assert shared.content == new_agreement.content
    assert shared.content != old_bytes
