"""Outbound notices (stored first, real delivery at the local SMTP sink, retry without duplicates,
once-per-due maintenance) and chat (citations per viewer, renter isolation, formulas, I-do-not-know)."""

from __future__ import annotations

import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from conftest import OWNER_EMAIL, SINK, mail_text, make_machine, make_rate, propose_contract, wait_for_mail, wait_until


def _notice_by_id(api, token, notice_id):
    data = api.get("/notifications", token).json()
    for n in data["notices"]:
        if n["id"] == notice_id:
            return n
    return None


def test_test_notice_route_real_delivery_list_read_and_scope(app_client, owner, add_renter):
    renter1 = add_renter("notif1@example.com", name="Nina", company_name="Nina Hire")
    renter2 = add_renter("notif2@example.com", name="Ned", company_name="Ned Plant")
    SINK.mailbox.clear()
    r = app_client.post("/notifications/test", owner["token"], body={
        "subject": "Fleet101 test notice", "message": "This is a test notification from Fleet101."})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["sent"] is True and out["channel"] == "email" and out["error"] is None and out["id"]
    # really delivered, observed at the local SMTP sink, to the signed-in user's held address only
    msg = wait_for_mail(lambda m: "Fleet101 test notice" in mail_text(m) and OWNER_EMAIL in ",".join(m["to"]))
    assert msg is not None, "test notice was not delivered to the local SMTP sink"
    assert all(addr == OWNER_EMAIL for addr in msg["to"])

    # the notice id is read back from the list with its state
    listed = app_client.get("/notifications", owner["token"]).json()
    assert set(listed) >= {"notices", "count", "unsure"}
    notice = _notice_by_id(app_client, owner["token"], out["id"])
    assert notice is not None and notice["sent"] is True and notice["failed"] is False and notice["read"] is False
    assert notice["state"] == "sent" and notice["kind"] == "test"

    # validation: fixed set for only, required fields for the test route
    assert app_client.get("/notifications?only=sideways", owner["token"]).status_code == 422
    missing = app_client.post("/notifications/test", owner["token"], body={"subject": "Only subject"})
    assert missing.status_code == 422 and missing.json().get("field") == "message"

    # mark read; read state persists; another person cannot read someone else's notice (404)
    read = app_client.post(f"/notifications/{out['id']}/read", owner["token"])
    assert read.status_code == 200 and read.json()["read"] is True
    assert _notice_by_id(app_client, owner["token"], out["id"])["read"] is True
    unread = app_client.get("/notifications?only=unread", owner["token"]).json()
    assert all(n["id"] != out["id"] for n in unread["notices"])
    assert _notice_by_id(app_client, renter1["token"], out["id"]) is None
    assert app_client.post(f"/notifications/{out['id']}/read", renter1["token"]).status_code == 404
    # contract/renters notices for one renter are invisible to another
    machine = make_machine(app_client, owner["token"], "EX-05-150", "excavator", 5, 100)
    make_rate(app_client, owner["token"], "excavator")
    propose_contract(app_client, owner["token"], renter1["id"], machine["id"], "C-NOTIF-001")
    n1 = app_client.get("/notifications", renter1["token"]).json()
    assert any("C-NOTIF-001" in (n.get("subject") or "") + (n.get("message") or "") for n in n1["notices"])
    assert app_client.get("/notifications", renter2["token"]).json()["count"] == 0


def test_event_notice_is_stored_first_retried_after_failure_and_never_sent_twice(app_client, owner, add_renter):
    renter = add_renter("retry@example.com", name="Rhea", company_name="Rhea Hire")
    machine = make_machine(app_client, owner["token"], "EX-08-151", "excavator", 8, 100)
    make_rate(app_client, owner["token"], "excavator")
    SINK.mailbox.clear()
    SINK.stop()
    try:
        started = time.time()
        created = app_client.post("/contracts", owner["token"], body={
            "contract_number": "C-RETRY-001", "renter_id": renter["id"], "machine_id": machine["id"],
            "rate_basis": "daily", "hire_start": "2024-03-01", "hire_end": "2024-03-08",
            "site_name": "Retry Site", "terms": "Dry hire."})
        elapsed = time.time() - started
        assert created.status_code == 200, created.text
        # the person got their answer at once although the mail service is down
        assert elapsed < 2.0, f"contract proposal waited {elapsed:.2f}s for the mail service"
        # the notice is stored before any send and shows its true state while the service is down
        renter_notices = app_client.get("/notifications", renter["token"]).json()["notices"]
        stored = next(n for n in renter_notices if "C-RETRY-001" in (n.get("subject") or "") + (n.get("message") or ""))
        notice_id = stored["id"]
        assert stored["sent"] is False
        time.sleep(0.3)
        assert not any("C-RETRY-001" in mail_text(m) for m in SINK.mailbox.snapshot())
    finally:
        SINK.start()
    # when the service is back the worker retries the open notice and it really arrives
    msg = wait_for_mail(lambda m: "C-RETRY-001" in mail_text(m) and "retry@example.com" in ",".join(m["to"]), timeout=10)
    assert msg is not None, "retried notice was not delivered after the mail service came back"
    ok = wait_until(lambda: (_notice_by_id(app_client, renter["token"], notice_id) or {}).get("sent"), timeout=6)
    assert ok
    final = _notice_by_id(app_client, renter["token"], notice_id)
    assert final["sent"] is True and final["failed"] is False
    # never sent twice: after a couple more worker ticks there is still exactly one such message
    time.sleep(1.6)
    copies = [m for m in SINK.mailbox.snapshot() if "C-RETRY-001" in mail_text(m) and "retry@example.com" in ",".join(m["to"])]
    assert len(copies) == 1, f"notice was delivered {len(copies)} times"


def test_due_maintenance_notice_raised_once_to_owner(app_client, owner):
    machine = make_machine(app_client, owner["token"], "EX-03-152", "excavator", 3, 500)
    SINK.mailbox.clear()
    sched = app_client.post("/maintenance-schedules", owner["token"], body={
        "machine_id": machine["id"], "interval_days": 1,
        "last_service_date": "2024-01-01", "last_service_hour_meter": 100})
    assert sched.status_code == 200, sched.text
    msg = wait_for_mail(lambda m: "for service" in mail_text(m) and OWNER_EMAIL in ",".join(m["to"]), timeout=8)
    assert msg is not None, "the owner's due-maintenance notice was not delivered"
    notices = app_client.get("/notifications", owner["token"]).json()["notices"]
    due_notices = [n for n in notices if n["kind"] == "maintenance_due"]
    assert len(due_notices) == 1 and due_notices[0]["sent"] is True
    assert "EX-03-152" in (due_notices[0]["message"] or "")
    # the same due cycle is not announced again on later ticks
    time.sleep(1.5)
    notices2 = app_client.get("/notifications", owner["token"]).json()["notices"]
    assert len([n for n in notices2 if n["kind"] == "maintenance_due"]) == 1
    copies = [m for m in SINK.mailbox.snapshot() if "for service" in mail_text(m) and OWNER_EMAIL in ",".join(m["to"])]
    assert len(copies) == 1


class KimiStub:
    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.lock = threading.Lock()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                return

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                messages = body.get("messages") or []
                system = next((m.get("content", "") for m in messages if m.get("role") == "system"), "")
                user = next((m.get("content", "") for m in messages if m.get("role") == "user"), "")
                with outer.lock:
                    outer.requests.append({"body": body, "system": system, "user": user})
                answer = outer.answer_for(system, user)
                payload = json.dumps({
                    "choices": [{"message": {"role": "assistant", "content": answer}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
                }).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    @staticmethod
    def answer_for(system: str, user: str) -> str:
        if "How is GST calculated" in user:
            return "GST = subtotal * PLATFORM_TAX_RATE; total = subtotal + GST. (Fleet101 general formula)"
        if "No passage from this customer's own records matched" in user:
            return "I do not know. I can answer questions about which machines are out on hire, when a machine is next due for service, where a machine is, and what is owed on an invoice."
        if "Passages from this customer's own records" in user:
            match = re.search(r"reference ([A-Za-z0-9._-]+)\)", user)
            ref = match.group(1) if match else "your record"
            return f"From your records: the reference is {ref} (source: {ref})."
        return "I do not know."


def _chat_ask(api, token, question):
    return api.post("/chat/ask", token, body={"question": question})


def test_chat_citations_isolation_formulas_and_i_do_not_know(app_client, owner, add_renter, monkeypatch):
    renter_a = add_renter("chat.a@example.com", name="Cleo", company_name="Cleo Hire")
    renter_b = add_renter("chat.b@example.com", name="Bram", company_name="Bram Plant")
    machine_a = make_machine(app_client, owner["token"], "EX-05-CA", "excavator", 5, 100)
    machine_b = make_machine(app_client, owner["token"], "EX-05-CB", "excavator", 5, 200)
    make_rate(app_client, owner["token"], "excavator", hourly=120, daily=700, weekly=3500)
    ca = propose_contract(app_client, owner["token"], renter_a["id"], machine_a["id"], "C-A-001")
    cb = propose_contract(app_client, owner["token"], renter_b["id"], machine_b["id"], "C-B-001")
    assert app_client.post(f"/contracts/{ca['id']}/accept", renter_a["token"], body={"seen_version": 1}).status_code == 200
    assert app_client.post(f"/contracts/{cb['id']}/accept", renter_b["token"], body={"seen_version": 1}).status_code == 200
    # machine A is out on hire with renter A; machine B is out on hire with renter B
    for renter, machine in ((renter_a, machine_a), (renter_b, machine_b)):
        b = app_client.post("/bookings", owner["token"], body={
            "machine_id": machine["id"], "renter_id": renter["id"], "site_name": "Chat Site",
            "expected_return_at": "2024-06-10T08:00:00+11:00"}).json()
        assert app_client.post(f"/bookings/{b['id']}/depart", owner["token"], body={
            "checked_out_at": "2024-06-01T08:00:00+11:00", "checkout_hour_meter": 100}).status_code == 200

    missing_q = app_client.post("/chat/ask", owner["token"], body={})
    assert missing_q.status_code == 422 and missing_q.json().get("field") == "question"

    # provider absent: clean I-do-not-know with what can be asked, known false, never a 500
    monkeypatch.delenv("KIMI_API_KEY", raising=False)
    monkeypatch.delenv("MOONSHOT_API_KEY", raising=False)
    absent = _chat_ask(app_client, owner["token"], "Which machines are out on hire?")
    assert absent.status_code == 200
    ab = absent.json()
    assert ab["known"] is False and ab["answer"].startswith("I do not know")
    assert "which machines are out on hire" in ab["answer"].lower()
    assert ab["sources"] == [] and ab["searched_by"] == ["words"]

    stub = KimiStub()
    stub.start()
    try:
        monkeypatch.setenv("KIMI_API_KEY", "test-kimi-key")
        monkeypatch.setenv("KIMI_BASE_URL", f"http://127.0.0.1:{stub.port}/v1")

        # owner: answers from the tenant's records with citations
        owner_ans = _chat_ask(app_client, owner["token"], "Which machines are out on hire?")
        assert owner_ans.status_code == 200
        oa = owner_ans.json()
        assert oa["known"] is True and oa["sources"]
        refs_owner = {s["reference"] for s in oa["sources"]}
        assert "EX-05-CA" in refs_owner and "EX-05-CB" in refs_owner
        assert oa["searched_by"] == ["words"]
        assert "EX-05-CA" in oa["answer"] or "EX-05-CB" in oa["answer"]

        # renter A: only their own records can be cited; renter B's records never appear
        a_ans = _chat_ask(app_client, renter_a["token"], "Which machines are out on hire?")
        assert a_ans.status_code == 200
        aa = a_ans.json()
        assert aa["known"] is True and aa["sources"]
        refs_a = {s["reference"] for s in aa["sources"]}
        assert "EX-05-CA" in refs_a
        assert not any(r in refs_a for r in ("EX-05-CB", "C-B-001", "C-B-001"))
        assert not any(s["record_type"] == "contract" and s["reference"] == "C-B-001" for s in aa["sources"])
        # the stub only saw passages from A's collection
        last_user = stub.requests[-1]["user"]
        assert "EX-05-CB" not in last_user and "C-B-001" not in last_user

        # renter B asks for a contract reference belonging to A: not in their collection -> I do not know, no nearest thing
        b_ans = _chat_ask(app_client, renter_b["token"], "What are the terms of contract C-A-001?")
        assert b_ans.status_code == 200
        bb = b_ans.json()
        assert bb["known"] is False and bb["answer"].startswith("I do not know")
        assert bb["sources"] == []
        assert "C-B-001" not in bb["answer"]

        # general formula answer from the product's built-in formulas
        formula_ans = _chat_ask(app_client, owner["token"], "How is GST calculated on a hire subtotal?")
        assert formula_ans.status_code == 200
        fa = formula_ans.json()
        assert fa["known"] is True and "GST = subtotal * PLATFORM_TAX_RATE" in fa["answer"]
        assert any("GST = subtotal * PLATFORM_TAX_RATE" in r["system"] and "rental_hours" in r["system"] for r in stub.requests)
        assert any("daily quantity = max(1, ceil(rental_hours / 24))" in r["system"] for r in stub.requests)

        # a question the records do not answer: I do not know, sources empty, known false
        unknown_ans = _chat_ask(app_client, owner["token"], "What is the capital of Mars?")
        assert unknown_ans.status_code == 200
        ua = unknown_ans.json()
        assert ua["known"] is False and ua["answer"].startswith("I do not know") and ua["sources"] == []

        # reindex rebuilds the viewer's passages; a new record is found after the index goes stale
        reindexed = app_client.post("/chat/reindex", owner["token"])
        assert reindexed.status_code == 200 and reindexed.json()["indexed_count"] > 0
        new_machine = make_machine(app_client, owner["token"], "EX-05-NEW", "excavator", 5, 300)
        new_ans = _chat_ask(app_client, owner["token"], "Where is machine EX-05-NEW?")
        assert new_ans.status_code == 200
        na = new_ans.json()
        assert na["known"] is True and any(s["reference"] == "EX-05-NEW" for s in na["sources"])
    finally:
        stub.stop()


def test_chat_passages_keep_locations_and_contacts_scoped(app_client, owner, add_renter):
    """The passages built for a viewer carry no contact details and no location from an unopened contract."""
    from app import chat_index, db
    from app.scope import Viewer

    renter_a = add_renter("passages.a@example.com", name="Paula", company_name="Paula Plant",
                          phone="+61290000111", address="9 Secret Lane, Sydney NSW 2000")
    renter_b = add_renter("passages.b@example.com", name="Peter", company_name="Peter Hire")
    machine = make_machine(app_client, owner["token"], "EX-05-PSG", "excavator", 5, 100)
    make_rate(app_client, owner["token"], "excavator")
    contract = propose_contract(app_client, owner["token"], renter_a["id"], machine["id"], "C-PSG-001")
    app_client.post(f"/machines/{machine['id']}/locations", owner["token"], body={
        "location_type": "site", "site_name": "Unopened Contract Site"})

    viewer_a = Viewer(user_id=renter_a["user_id"], tenant_id=owner["tenant"], role="renter",
                      email="passages.a@example.com")
    tdb = db.tenant_db(owner["tenant"])
    before = chat_index.build_passages(tdb, viewer_a)
    # the contract is only proposed: its site location must not be in the renter's passages
    assert not any("Unopened Contract Site" in p["text"] for p in before)
    # no e-mail, phone or address of either side is ever in a chat passage
    blob = json.dumps(before)
    for secret in ("passages.a@example.com", "+61290000111", "9 Secret Lane", "owner@fleet101.example"):
        assert secret not in blob, secret
    # no passage from another renter's data
    assert not any(p["metadata"]["viewer_key"] != renter_a["user_id"] for p in before)

    # once the renter accepts the open contract the current location is part of their passages
    assert app_client.post(f"/contracts/{contract['id']}/accept", renter_a["token"], body={"seen_version": 1}).status_code == 200
    after = chat_index.build_passages(tdb, viewer_a)
    assert any(p["metadata"]["record_type"] == "machine" and "Unopened Contract Site" in p["text"] for p in after)
    blob_after = json.dumps(after)
    for secret in ("passages.a@example.com", "+61290000111", "9 Secret Lane", "owner@fleet101.example"):
        assert secret not in blob_after, secret
    # the other renter still has no passage for this machine or site
    viewer_b = Viewer(user_id=renter_b["user_id"], tenant_id=owner["tenant"], role="renter",
                      email="passages.b@example.com")
    other = chat_index.build_passages(tdb, viewer_b)
    assert not any("Unopened Contract Site" in p["text"] or "EX-05-PSG" in p["text"] for p in other)


def test_corrections_to_a_bookings_and_payment_notify_the_renter(app_client, owner, add_renter):
    renter = add_renter("corrnotify@example.com", name="Cora", company_name="Cora Civil")
    machine = make_machine(app_client, owner["token"], "EX-05-CNF", "excavator", 5, 100)
    make_rate(app_client, owner["token"], "excavator", hourly=120, daily=700, weekly=3500)
    b = app_client.post("/bookings", owner["token"], body={
        "machine_id": machine["id"], "renter_id": renter["id"], "site_name": "Notify Site",
        "expected_return_at": "2024-02-01T16:00:00+11:00"}).json()
    assert app_client.post(f"/bookings/{b['id']}/depart", owner["token"], body={
        "checked_out_at": "2024-01-25T07:30:00+11:00", "checkout_hour_meter": 100}).status_code == 200
    assert app_client.post(f"/bookings/{b['id']}/check-in", owner["token"], body={
        "checkin_hour_meter": 200, "checked_in_at": "2024-02-01T16:30:00+11:00"}).status_code == 200
    inv = app_client.post("/invoices", owner["token"], body={
        "invoice_number": "INV-CNF-001", "issue_date": "2024-02-05", "booking_id": b["id"]}).json()
    pay = app_client.post(f"/invoices/{inv['id']}/payments", owner["token"], body={
        "payment_date": "2024-02-10", "amount": 1000.0, "method": "bank_transfer", "reference": "CNF-PAY-1"}).json()
    SINK.mailbox.clear()

    # a corrected payment changes what the renter owes: the renter is told
    pc = app_client.post(f"/payments/{pay['id']}/corrections", owner["token"], body={
        "field_name": "amount", "new_value": "900", "reason": "Recorded wrong amount"})
    assert pc.status_code == 200, pc.text
    msg = wait_for_mail(lambda m: "Payment correction recorded" in mail_text(m)
                        and "corrnotify@example.com" in ",".join(m["to"]), timeout=8)
    assert msg is not None, "payment correction notice was not delivered to the renter"
    # a corrected booking changes their hire record: the renter is told, and the affected invoice is named
    SINK.mailbox.clear()
    bc = app_client.post(f"/bookings/{b['id']}/corrections", owner["token"], body={
        "field_name": "checked_in_at", "new_value": "2024-02-02T16:30:00+11:00", "reason": "Return time corrected"})
    assert bc.status_code == 200, bc.text
    assert bc.json()["affected_invoice_ids"] == [inv["id"]] and bc.json()["rental_hours"] == 201.0
    msg2 = wait_for_mail(lambda m: "was corrected" in mail_text(m) and "corrnotify@example.com" in ",".join(m["to"]), timeout=8)
    assert msg2 is not None, "booking correction notice was not delivered to the renter"
    assert "INV-CNF-001" in mail_text(msg2) or str(inv["id"]) in mail_text(msg2)
    kinds = {n["kind"] for n in app_client.get("/notifications", renter["token"]).json()["notices"]}
    assert {"payment_corrected", "booking_corrected"} <= kinds


def test_notification_block_backs_notice_store_list_and_read(app_client, owner, monkeypatch):
    """B4: notices are stored, listed and marked read through the notification block."""
    from factory_stamped import store_blocks

    actions: list[str] = []
    real_run = store_blocks.run

    def spy(block_id, /, **kwargs):
        if block_id == "notification":
            actions.append(str(kwargs.get("action")))
        return real_run(block_id, **kwargs)

    monkeypatch.setattr(store_blocks, "run", spy)
    posted = app_client.post("/notifications/test", owner["token"], body={
        "subject": "Block test", "message": "Stored by the notification block."})
    assert posted.status_code == 200, posted.text
    notice_id = posted.json()["id"]
    assert notice_id
    listed = app_client.get("/notifications", owner["token"])
    assert listed.status_code == 200 and any(n["id"] == notice_id for n in listed.json()["notices"])
    read = app_client.post(f"/notifications/{notice_id}/read", owner["token"])
    assert read.status_code == 200 and read.json()["read"] is True
    assert "notify" in actions and "notices" in actions and "mark_read" in actions


def test_chat_block_receives_viewer_collection_prompt_and_failure_is_i_do_not_know(app_client, owner, monkeypatch):
    """B10: the chat block is called with use_rag, the viewer's own collection, tenant and prompt; an error is I do not know."""
    from factory_stamped import store_blocks

    calls: list[dict] = []
    real_run = store_blocks.run

    def spy(block_id, /, **kwargs):
        if block_id == "chat":
            calls.append(dict(kwargs))
            return {"status": "error", "error": "provider unavailable"}
        return real_run(block_id, **kwargs)

    monkeypatch.setattr(store_blocks, "run", spy)
    monkeypatch.setenv("KIMI_API_KEY", "test-kimi-key")
    answered = app_client.post("/chat/ask", owner["token"], body={"question": "Where is my machine?"})
    assert answered.status_code == 200, answered.text
    body = answered.json()
    assert body["known"] is False and body["answer"].startswith("I do not know")
    assert calls, "the chat block was not called"
    call = calls[-1]
    assert call.get("use_rag") is True
    assert call.get("tenant_id") == owner["tenant"]
    assert call.get("project_id") == f"{owner['tenant']}:{owner['user_id']}"
    prompt = call.get("system_prompt") or ""
    assert "I do not know" in prompt and "GST = subtotal" in prompt and "rental_hours" in prompt


def test_vector_search_block_rebuilds_searches_and_counts_viewer_collections(app_client, owner, monkeypatch):
    """B11: vector_search collections are per viewer, carry citation metadata and are rebuilt when stale."""
    from factory_stamped import store_blocks

    calls: list[tuple[str, str, dict]] = []
    real_run = store_blocks.run

    def spy(block_id, /, **kwargs):
        if block_id == "vector_search":
            calls.append((str(kwargs.get("operation")), str(kwargs.get("collection")), dict(kwargs.get("input") or {})))
        return real_run(block_id, **kwargs)

    monkeypatch.setattr(store_blocks, "run", spy)
    make_machine(app_client, owner["token"], "EX-VS-001", "excavator", 5, 100)
    collection = f"{owner['tenant']}:{owner['user_id']}"
    reindexed = app_client.post("/chat/reindex", owner["token"])
    assert reindexed.status_code == 200, reindexed.text
    assert reindexed.json()["indexed_count"] >= 1
    operations = [op for op, _, _ in calls]
    assert {"delete_collection", "create_collection", "add", "count"} <= set(operations)
    assert all(coll == collection for _, coll, _ in calls if coll)
    add_input = next(payload for op, _, payload in calls if op == "add")
    documents = add_input["documents"]
    assert documents and all(
        d["metadata"]["tenant_id"] == owner["tenant"] and d["metadata"]["viewer_key"] == owner["user_id"]
        for d in documents
    )

    make_machine(app_client, owner["token"], "EX-VS-002", "excavator", 5, 200)
    calls.clear()
    asked = app_client.post("/chat/ask", owner["token"], body={"question": "Where is machine EX-VS-002?"})
    assert asked.status_code == 200, asked.text
    operations = [op for op, _, _ in calls]
    assert {"create_collection", "add", "count", "search"} <= set(operations)
    search_input = next(payload for op, _, payload in calls if op == "search")
    assert "EX-VS-002" in search_input["query"]
    assert all(coll == collection for _, coll, _ in calls)
