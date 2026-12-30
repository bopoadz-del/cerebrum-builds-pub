"""Monthly and export documents, formula escaping, chat citations and I do not
know, public token refusal and audit verification with tamper detection."""

from __future__ import annotations

from conftest import (
    add_staff, auth, book_tool, days, hand_out, make_customer, make_tool,
    open_shop, record_deposit, returned_hire,
)


def test_chat_answers_from_own_records_with_citations(client):
    shop = open_shop(client)
    H = shop["headers"]
    customer = make_customer(client, H, name="Chat Customer", email="chat@example.com")
    tool = make_tool(client, H, number="T-114", daily_price="50.00", deposit="300.00")
    booking = book_tool(client, H, customer["customer_id"], tool["tool_id"], from_date=days(0), to_date=days(4))
    record_deposit(client, H, booking["booking_id"])
    hire = hand_out(client, H, booking["booking_id"])

    where = client.post("/api/chat/ask", json={"question": "Where is tool T-114 and when is it due back?"}, headers=H)
    assert where.status_code == 200, where.text
    body = where.json()
    assert body["known"] is True
    assert "HR-0001" in body["answer"] and days(4) in body["answer"] and "Chat Customer" in body["answer"]
    types = {c["type"] for c in body["citations"]}
    assert {"hire", "tool", "customer"} <= types

    charges = client.post("/api/chat/ask", json={"question": "What do the charges on hire HR-0001 come to?"}, headers=H).json()
    assert charges["known"] is True
    assert "250.00" in charges["answer"] and "12.50" in charges["answer"] and "262.50" in charges["answer"]
    assert any(c["type"] == "hire" and c["reference"] == "HR-0001" for c in charges["citations"])

    late = client.post("/api/chat/ask", json={"question": "What is late?"}, headers=H).json()
    assert late["known"] is True and "late today" in late["answer"].lower()

    free = make_tool(client, H, number="T-777", daily_price="30.00", deposit="100.00")
    avail = client.post("/api/chat/ask", json={"question": f"Which tools are free from {days(7)} to {days(8)}?"}, headers=H).json()
    assert avail["known"] is True and "T-777" in avail["answer"] and avail["citations"]

    unknown = client.post("/api/chat/ask", json={"question": "What is the weather on Mars?"}, headers=H).json()
    assert unknown["known"] is False and unknown["answer"].startswith("I do not know") and unknown["citations"] == []
    assert "which tool is where" in unknown["answer"]

    photo = client.post("/api/chat/ask", json={"question": "Show me the customer ID photo"}, headers=H).json()
    assert photo["known"] is False and "not shown" in photo["answer"].lower()

    # A question about another shop's tool is not found here.
    other = open_shop(client, shop_name="Other", email="other.manager@example.com")
    foreign = make_tool(client, other["headers"], number="Z-999")
    foreign_q = client.post("/api/chat/ask", json={"question": "Where is tool Z-999?"}, headers=H).json()
    assert foreign_q["known"] is False and "not found" in foreign_q["answer"].lower() and foreign_q["citations"] == []
    # Empty question refused naming the field.
    missing = client.post("/api/chat/ask", json={}, headers=H)
    assert missing.status_code == 422 and "question" in missing.text


def test_audit_trail_manager_only_and_verify_detects_tampering(client):
    shop = open_shop(client)
    H = shop["headers"]
    counter = add_staff(client, H)
    customer = make_customer(client, H, name="Audit Customer", email="audit@example.com")
    tool = make_tool(client, H, number="T-800", daily_price="50.00", deposit="300.00")
    bk = book_tool(client, H, customer["customer_id"], tool["tool_id"])
    record_deposit(client, H, bk["booking_id"])
    hand_out(client, H, bk["booking_id"])
    assert client.get("/api/audit", headers=counter["headers"]).status_code == 403
    assert client.get("/api/audit/verify", headers=counter["headers"]).status_code == 403
    listing = client.get("/api/audit?limit=100", headers=H)
    assert listing.status_code == 200
    body = listing.json()
    assert body["count"] >= 5 and body["total"] >= 5
    actions = [e["action"] for e in body["entries"]]
    assert "booking.created" in actions and "deposit.taken" in actions and "hire.handed_out" in actions
    assert all(e["principal_id"] == shop["user_id"] for e in body["entries"])
    verified = client.get("/api/audit/verify", headers=H).json()
    assert verified["verified"] is True and verified["records_walked"] >= 5 and verified["violations"] == []
    # Tamper with one stored entry: the chain verification finds and names it.
    from app import db

    changed = db.get_db().update("audit_trail_entries", {"action": "tampered.action"}, {"tenant_id": shop["shop_id"], "number": 1})
    assert changed == 1
    tampered = client.get("/api/audit/verify", headers=H).json()
    assert tampered["verified"] is False and len(tampered["violations"]) >= 1


def test_report_and_export_role_access_and_whole_files(client):
    shop = open_shop(client)
    H = shop["headers"]
    counter = add_staff(client, H)
    workshop = add_staff(client, H, name="Wafa", email="wafa@example.com", role="workshop")
    # Counter may run reports for the shop; workshop may not.
    assert client.post("/api/reports/monthly", json={"format": "pdf"}, headers=counter["headers"]).status_code == 200
    assert client.post("/api/reports/monthly", json={"format": "pdf"}, headers=workshop["headers"]).status_code == 403
    assert client.post("/api/exports/data", json={"format": "csv"}, headers=workshop["headers"]).status_code == 403
    # Export PDF is whole and readable.
    pdf = client.post("/api/exports/data", json={"format": "pdf"}, headers=H)
    assert pdf.status_code == 200 and pdf.json()["content_type"] == "application/pdf"
    dl = client.get(f"/api/documents/{pdf.json()['document_id']}/download", headers=H)
    assert dl.status_code == 200 and dl.content.startswith(b"%PDF") and len(dl.content) > 1000
    # Another shop cannot download the document.
    other = open_shop(client, shop_name="Other", email="other.manager@example.com")
    assert client.get(f"/api/documents/{pdf.json()['document_id']}/download", headers=other["headers"]).status_code == 404
    # A made-up public token is refused.
    assert client.get("/public/documents/made-up-public-token").status_code == 404
