"""The monthly spreadsheet, the shop assistant, and outbound notices really delivered."""

from __future__ import annotations

import base64
import io
import os
import socket
import socketserver
import threading

from conftest import add_customer, add_tool, bearer, booked_hire, day, hand_out, return_tool, signed_in, staff_token


def _hire_in_month(client, token, number="HD-001", name="Jamie Customer", email="jamie@example.com",
                   price="45.00", deposit="100.00", from_offset=-4, to_offset=-3):
    customer = add_customer(client, token, name=name, email=email)
    tool = add_tool(client, token, number=number, daily_price=price, deposit=deposit)
    booking = client.post("/api/bookings", json={"tool_id": tool["tool_id"], "customer_id": customer["customer_id"],
                                                 "from_date": day(from_offset), "to_date": day(to_offset)},
                          headers=bearer(token)).json()
    bid = booking["booking_id"]
    client.post(f"/api/bookings/{bid}/deposit", json={"amount": deposit}, headers=bearer(token))
    hand_out(client, token, bid)
    return customer, tool, booking


def test_monthly_report_shows_hires_cancelled_ones_and_totals_and_is_formula_safe(client):
    token, shop_id, owner_id = signed_in(client)
    # a hire that comes back late and is settled, with a customer name that looks like a formula
    customer, tool, booking = _hire_in_month(client, token, name="=cmd|' /C calc'!A0", email="formula@example.com")
    return_tool(client, token, booking["booking_id"], day(0))
    client.post(f"/api/bookings/{booking['booking_id']}/settle", headers=bearer(token))
    # a booking called off before hand-out is shown as cancelled and counted in its booked from_date's month
    other = add_customer(client, token, name="+Cancelled Customer", email="cancelled@example.com")
    cancelled = client.post("/api/bookings", json={"tool_id": tool["tool_id"], "customer_id": other["customer_id"],
                                                   "from_date": day(0), "to_date": day(1)}, headers=bearer(token)).json()
    client.post(f"/api/bookings/{cancelled['booking_id']}/cancel", headers=bearer(token))
    report = client.get("/api/reports/monthly", params={"within_month": day(0)}, headers=bearer(token))
    assert report.status_code == 200, report.text
    body = report.json()
    assert body["month"] == day(0)[:7] and body["row_count"] == 2
    xlsx = client.get(f"/api/files/{body['xlsx_file_id']}", headers=bearer(token))
    csv_file = client.get(f"/api/files/{body['csv_file_id']}", headers=bearer(token))
    assert xlsx.status_code == 200 and xlsx.content[:2] == b"PK"
    assert xlsx.headers["x-content-type-options"] == "nosniff"
    text = csv_file.content.decode("utf-8")
    assert "Customer,Tool number" in text
    assert "'=cmd" in text and "'+Cancelled Customer" in text or "'+Cancelled" in text
    assert "cancelled" in text and "closed" in text
    # the xlsx keeps the typed text as text, never as a formula
    import openpyxl
    workbook = openpyxl.load_workbook(io.BytesIO(xlsx.content))
    cells = {}
    for sheet in workbook.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                if isinstance(cell.value, str) and ("cmd" in cell.value or "Cancelled" in cell.value):
                    cells[cell.value] = cell.data_type
    assert cells, "the typed names are in the spreadsheet"
    assert all(kind == "s" for kind in cells.values()), cells
    # the totals row adds up the counted hires only: one hire with 90.00 and a 135.00 late fee
    assert "Totals" in text
    totals_line = [line for line in text.splitlines() if line.startswith("Totals")][0]
    assert "90.00" in totals_line and "135.00" in totals_line


def test_empty_month_still_gives_headers_and_zero_totals(client):
    token, shop_id, owner_id = signed_in(client)
    far = "2030-05-15"
    report = client.get("/api/reports/monthly", params={"within_month": far}, headers=bearer(token))
    assert report.status_code == 200
    body = report.json()
    assert body["row_count"] == 0 and body["month"] == "2030-05"
    text = client.get(f"/api/files/{body['csv_file_id']}", headers=bearer(token)).content.decode("utf-8")
    lines = [line for line in text.splitlines() if line.strip()]
    assert len(lines) == 2 and lines[0].startswith("Customer,Tool number")
    assert lines[1].startswith("Totals") and "0.00" in lines[1]


def test_monthly_report_counts_the_corrected_value_only(client):
    token, shop_id, owner_id = signed_in(client)
    workshop_token, _ = staff_token(client, token, "Wendy Workshop", "wendy@example.com", "Wendy-Workshop-2027!", "workshop")
    customer, tool, booking = _hire_in_month(client, token, number="HD-001", price="45.00", deposit="100.00")
    bid = booking["booking_id"]
    return_tool(client, token, bid, day(0))
    charge = client.post(f"/api/bookings/{bid}/damage-charges", data={"description": "Crack", "cost": "80.00"},
                         files={"photo": ("d.png", b"\x89PNG\r\n\x1a\nd", "image/png")}, headers=bearer(workshop_token)).json()
    client.post(f"/api/damage-charges/{charge['damage_charge_id']}/approve", json={"approved_cost": "80.00"}, headers=bearer(token))
    settled = client.post(f"/api/bookings/{bid}/settle", headers=bearer(token)).json()
    before = client.get(f"/api/reports/monthly", params={"within_month": day(0)}, headers=bearer(token)).json()
    assert "135.00" in client.get(f"/api/files/{before['csv_file_id']}", headers=bearer(token)).content.decode()
    client.post(f"/api/bookings/{bid}/corrections",
                json={"field_name": "daily_price", "old_value": "45.00", "new_value": "40.00",
                      "reason": "Daily price entered wrong"}, headers=bearer(token))
    after = client.get(f"/api/reports/monthly", params={"within_month": day(0)}, headers=bearer(token)).json()
    text = client.get(f"/api/files/{after['csv_file_id']}", headers=bearer(token)).content.decode()
    assert "120.00" in text and "135.00" not in text


def test_shop_assistant_answers_by_rule_with_citations_and_says_i_do_not_know(client):
    token, shop_id, owner_id = signed_in(client)
    customer, tool, booking = booked_hire(client, token, number="HD-001", from_offset=-4, to_offset=-3)
    bid = booking["booking_id"]
    hand_out(client, token, bid)
    answer = client.post("/api/chat", json={"question": "Where is tool HD-001 and who has it?"}, headers=bearer(token)).json()
    assert answer["known"] is True
    assert "HD-001" in answer["answer"] and "Customer of HD-001" in answer["answer"]
    assert any(c["type"] == "tool" and c["id"] == tool["tool_id"] for c in answer["citations"])
    late = client.post("/api/chat", json={"question": "What is late today?"}, headers=bearer(token)).json()
    assert late["known"] is True and "HD-001" in late["answer"] and "late" in late["answer"]
    free = client.post("/api/chat", json={"question": f"Which tools are free from {day(10)} to {day(11)}?"},
                       headers=bearer(token)).json()
    assert free["known"] is True and "HD-001" in free["answer"]
    unknown = client.post("/api/chat", json={"question": "What is the weather in Hobart?"}, headers=bearer(token)).json()
    assert unknown["known"] is False and "I do not know" in unknown["answer"]
    assert unknown["suggestions"] and "Where is tool HD-001" in " ".join(unknown["suggestions"])
    assert unknown["citations"] == []


class _SmtpSink(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def _serve_smtp():
    received: list[str] = []

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            self.wfile.write(b"220 hiresink localhost\r\n")
            data_mode = False
            body: list[str] = []
            while True:
                line = self.rfile.readline()
                if not line:
                    break
                if data_mode:
                    if line.strip() == b".":
                        received.append(b"".join(body).decode("utf-8", "replace"))
                        body = []
                        data_mode = False
                        self.wfile.write(b"250 ok\r\n")
                    else:
                        body.append(line)
                    continue
                command = line.decode("utf-8", "replace").strip()
                upper = command.upper()
                if upper.startswith("EHLO"):
                    self.wfile.write(b"250-hiresink\r\n250 OK\r\n")
                elif upper.startswith(("HELO", "MAIL FROM", "RCPT TO")):
                    self.wfile.write(b"250 ok\r\n")
                elif upper.startswith("DATA"):
                    self.wfile.write(b"354 go on\r\n")
                    data_mode = True
                elif upper.startswith("QUIT"):
                    self.wfile.write(b"221 bye\r\n")
                    break
                else:
                    self.wfile.write(b"250 ok\r\n")

    server = _SmtpSink(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, received


def test_one_notification_is_really_delivered_and_a_failure_stays_open(client):
    token, shop_id, owner_id = signed_in(client)
    counter = client.post("/api/staff", json={"name": "Casey Counter", "email": "casey@example.com",
                                              "password": "Casey-Counter-2027!", "role": "counter"}, headers=bearer(token)).json()
    # no mail server yet: the notice is stored first and stays open, never lost and never a failure of the request
    failed = client.post("/api/notifications/send", json={"staff_id": counter["user_id"], "kind": "test_message"},
                         headers=bearer(token))
    assert failed.status_code == 200
    assert failed.json()["sent"] is False and failed.json()["status"] == "open"
    notice_id = failed.json()["notice_id"]
    # now a real SMTP sink answers on a port of its own
    server, received = _serve_smtp()
    port = server.server_address[1]
    os.environ["SMTP_URL"] = f"smtp://127.0.0.1:{port}"
    os.environ["MAIL_FROM"] = "hiredesk@example.com"
    try:
        listed = client.get("/api/notifications", headers=bearer(token))
        assert listed.status_code == 200
        # the open notice is tried again on the notice-list path and goes out once
        notices = listed.json()["notifications"]
        mine = next(n for n in notices if n["notice_id"] == notice_id)
        assert mine["state"] == "sent" and mine["sent_at"]
        assert len(received) == 1
        assert "casey@example.com" in received[0]
        assert "hiredesk@example.com" in received[0]
        # a second look does not send it again
        client.get("/api/notifications", headers=bearer(token))
        assert len(received) == 1
        # and a new message is delivered and observed at the receiving end
        sent = client.post("/api/notifications/send", json={"staff_id": counter["user_id"], "kind": "account_notice"},
                           headers=bearer(token)).json()
        assert sent["sent"] is True and sent["channel"] == "smtp"
        assert len(received) == 2
    finally:
        server.shutdown()
        server.server_close()
        os.environ.pop("SMTP_URL", None)


def test_closing_an_account_stores_the_closure_notice_for_the_closed_person(client):
    token, shop_id, owner_id = signed_in(client)
    counter = client.post("/api/staff", json={"name": "Casey Counter", "email": "casey@example.com",
                                              "password": "Casey-Counter-2027!", "role": "counter"},
                          headers=bearer(token)).json()
    closed = client.post(f"/api/staff/{counter['user_id']}/close", json={"reason": "Left the business"},
                         headers=bearer(token))
    assert closed.status_code == 200 and closed.json()["state"] == "closed"
    from app import store
    notices = store.get().read("notification_log", {"shop_id": shop_id}, order="-id")
    mine = [n for n in notices if n["kind"] == "account_closed" and n["recipient"] == "casey@example.com"]
    assert mine, "the person whose account was closed is told"
    assert "closed" in mine[0]["subject"].lower() and "closed" in mine[0]["message"].lower()
    listed = client.get("/api/notifications", headers=bearer(token)).json()["notifications"]
    assert any(n["kind"] == "account_closed" and n["recipient"] == "casey@example.com" for n in listed)
