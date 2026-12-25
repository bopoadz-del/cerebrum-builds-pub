"""Rental contracts: catalogue pricing, versioning, stale acceptance, proposer refusal, counter and contacts."""

from __future__ import annotations

from conftest import SINK, make_machine, make_rate, propose_contract, wait_for_mail


def test_contract_pricing_versioning_stale_accept_self_refusal_and_contacts(app_client, owner, add_renter):
    renter = add_renter("contract.a@example.com", name="Cara", company_name="Cara Plant", phone="+61290000011")
    other = add_renter("contract.b@example.com", name="Dev", company_name="Dev Hire")
    app_client.patch("/auth/me", owner["token"], body={"name": "Owner One", "phone": "+61290000000", "address": "1 George St"})
    machine = make_machine(app_client, owner["token"], "EX-05-070", "excavator", 5, 100)

    # no rate yet -> proposing is refused naming class and date
    no_rate = app_client.post("/contracts", owner["token"], body={
        "contract_number": "C-NORATE-1", "renter_id": renter["id"], "machine_id": machine["id"], "rate_basis": "daily",
        "hire_start": "2024-03-01", "hire_end": "2024-03-08", "site_name": "North Shore", "terms": "Dry hire."})
    assert no_rate.status_code == 409 and "excavator" in no_rate.text and "2024-03-01" in no_rate.text
    assert app_client.get("/contracts", owner["token"]).json()["count"] == 0

    make_rate(app_client, owner["token"], "excavator", effective_from="2024-02-01", hourly=120, daily=700, weekly=3500)
    # a rate entered later does not apply before its effective date
    before = app_client.post("/contracts", owner["token"], body={
        "contract_number": "C-EARLY-1", "renter_id": renter["id"], "machine_id": machine["id"], "rate_basis": "daily",
        "hire_start": "2024-01-15", "hire_end": "2024-01-20", "site_name": "North Shore", "terms": "Dry hire."})
    assert before.status_code == 409 and "2024-01-15" in before.text

    # renter cannot propose
    assert app_client.post("/contracts", renter["token"], body={
        "contract_number": "C-R-1", "renter_id": renter["id"], "machine_id": machine["id"], "rate_basis": "daily",
        "hire_start": "2024-03-01", "hire_end": "2024-03-08", "site_name": "S", "terms": "T"}).status_code == 403

    contract = propose_contract(app_client, owner["token"], renter["id"], machine["id"], "C-2024-001")
    assert contract["status"] == "proposed" and contract["version"] == 1 and contract["proposed_by"] == owner["user_id"]
    assert contract["rate_basis"] == "daily" and contract["hourly_rate"] == 120.0 and contract["daily_rate"] == 700.0
    assert contract["weekly_rate"] == 3500.0 and contract["rate_effective_from"] == "2024-02-01"
    cid = contract["id"]

    # duplicate contract_number refused naming the field
    dup = app_client.post("/contracts", owner["token"], body={
        "contract_number": "C-2024-001", "renter_id": renter["id"], "machine_id": machine["id"], "rate_basis": "daily",
        "hire_start": "2024-03-01", "hire_end": "2024-03-08", "site_name": "North Shore", "terms": "Dry hire."})
    assert dup.status_code == 422 and dup.json().get("field") == "contract_number"

    # read: both sides see terms and money and the other by name; contact details hidden until accepted
    owner_view = app_client.get(f"/contracts/{cid}", owner["token"]).json()
    renter_view = app_client.get(f"/contracts/{cid}", renter["token"]).json()
    assert owner_view["renter_name"] == "Cara Plant" and renter_view["owner_name"] == "Owner One"
    for view in (owner_view, renter_view):
        assert view["renter_email"] is None and view["renter_phone"] is None
        assert view["owner_email"] is None and view["owner_phone"] is None
    assert app_client.get(f"/contracts/{cid}", other["token"]).status_code == 404
    assert app_client.get("/contracts", other["token"]).json()["count"] == 0
    assert app_client.get("/contracts?status=proposed", owner["token"]).json()["count"] == 1
    assert app_client.get("/contracts", renter["token"]).json()["count"] == 1
    # contract list items do not carry e-mail or phone before acceptance
    listed = app_client.get("/contracts", owner["token"]).json()["contracts"][0]
    assert "renter_email" not in listed and "owner_phone" not in listed

    # the proposer cannot accept, refuse or counter their own version
    for path, body in (("accept", {"seen_version": 1}), ("refuse", {"reason": "Mine"}), ("counter", {
            "rate_basis": "weekly", "hire_start": "2024-03-01", "hire_end": "2024-03-08",
            "site_name": "North Shore", "terms": "Counter", "seen_version": 1})):
        refused = app_client.post(f"/contracts/{cid}/{path}", owner["token"], body=body)
        assert refused.status_code == 403, f"owner {path} on own version should be 403: {refused.status_code} {refused.text}"

    # the proposer changes terms: each change bumps the version and notifies the other side
    patched = app_client.patch(f"/contracts/{cid}", owner["token"], body={
        "hire_end": "2024-03-10", "reason": "Extended hire by two days"})
    assert patched.status_code == 200 and patched.json()["version"] == 2 and patched.json()["hire_end"] == "2024-03-10"
    # only the proposing side may change it; renter cannot patch owner's version
    assert app_client.patch(f"/contracts/{cid}", renter["token"], body={"term": "x", "reason": "No"}).status_code == 422
    assert app_client.patch(f"/contracts/{cid}", renter["token"], body={"site_name": "Hijack", "reason": "No"}).status_code == 403
    # stale acceptance: renter last saw version 1 -> refused with the change shown
    stale = app_client.post(f"/contracts/{cid}/accept", renter["token"], body={"seen_version": 1})
    assert stale.status_code == 409, stale.text
    data = stale.json()
    assert data["current_version"] == 2 and data["seen_version"] == 1
    assert data["change"]["hire_end"] == "2024-03-10"
    assert data["current_state"]["hire_end"] == "2024-03-10"
    # the renter is notified of the changed terms (stored notice, delivered by the worker)
    renter_notice = wait_for_mail(lambda m: "C-2024-001" in m["raw"] and "contract.a@example.com" in ",".join(m["to"]))
    assert renter_notice is not None, "contract proposal/changed notice not delivered to the renter's held email"
    # still not accepted, contacts still hidden
    assert app_client.get(f"/contracts/{cid}", renter["token"]).json()["renter_email"] is None

    # accept at the version seen: contacts open only now, for this contract only
    accepted = app_client.post(f"/contracts/{cid}/accept", renter["token"], body={"seen_version": 2})
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["status"] == "accepted" and accepted.json()["accepted_version"] == 2
    opened = app_client.get(f"/contracts/{cid}", owner["token"]).json()
    assert opened["renter_email"] == "contract.a@example.com" and opened["renter_phone"] == "+61290000011"
    assert opened["owner_email"] == "owner@fleet101.example" and opened["owner_phone"] == "+61290000000"
    # another contract for another renter does not show these contacts
    machine2 = make_machine(app_client, owner["token"], "EX-08-071", "excavator", 8, 50)
    contract2 = propose_contract(app_client, owner["token"], other["id"], machine2["id"], "C-2024-002")
    other_view = app_client.get(f"/contracts/{contract2['id']}", owner["token"]).json()
    assert other_view["renter_email"] is None and other_view["renter_phone"] is None
    # a later rate change applies to new contracts only; the accepted contract keeps its snapshot
    sup = app_client.post("/rates/1/supersede", owner["token"], body={
        "hourly_rate": 130, "daily_rate": 760, "weekly_rate": 3800, "reason": "Fuel surcharge applied"})
    assert sup.status_code == 200
    kept = app_client.get(f"/contracts/{cid}", owner["token"]).json()
    assert kept["daily_rate"] == 700.0 and kept["accepted_version"] == 2
    new_uses = propose_contract(app_client, owner["token"], other["id"], machine2["id"], "C-2024-003", hire_start="2024-03-02", hire_end="2024-03-05")
    assert new_uses["daily_rate"] == 760.0


def test_renter_counter_is_answered_by_owner_and_withdraw_refuse(app_client, owner, add_renter):
    renter = add_renter("counter@example.com", name="Cora", company_name="Cora Hire")
    machine = make_machine(app_client, owner["token"], "EX-10-080", "excavator", 10, 100)
    make_rate(app_client, owner["token"], "excavator", hourly=120, daily=700, weekly=3500)
    contract = propose_contract(app_client, owner["token"], renter["id"], machine["id"], "C-CNT-001")
    cid = contract["id"]

    # renter counters with changed terms and seen_version 1 -> new version proposed by the renter
    counter = app_client.post(f"/contracts/{cid}/counter", renter["token"], body={
        "rate_basis": "weekly", "hire_start": "2024-03-01", "hire_end": "2024-03-15",
        "site_name": "South Shore", "terms": "Counter: dry hire, fuel included.", "seen_version": 1})
    assert counter.status_code == 200, counter.text
    cbody = counter.json()
    assert cbody["status"] == "proposed" and cbody["version"] == 2 and cbody["proposed_by"] == renter["id"]
    assert cbody["weekly_rate"] == 3500.0
    assert app_client.get(f"/contracts/{cid}", owner["token"]).json()["rate_basis"] == "weekly"
    # stale counter refused
    stale = app_client.post(f"/contracts/{cid}/counter", renter["token"], body={
        "rate_basis": "hourly", "hire_start": "2024-03-01", "hire_end": "2024-03-15",
        "site_name": "X", "terms": "Y", "seen_version": 1})
    assert stale.status_code == 403  # renter now proposed current version: not theirs to answer
    owner_stale = app_client.post(f"/contracts/{cid}/accept", owner["token"], body={"seen_version": 1})
    assert owner_stale.status_code == 409 and owner_stale.json()["current_version"] == 2
    # the renter cannot accept their own counter; the owner answers it (not a dead end)
    self_accept = app_client.post(f"/contracts/{cid}/accept", renter["token"], body={"seen_version": 2})
    assert self_accept.status_code == 403
    accepted = app_client.post(f"/contracts/{cid}/accept", owner["token"], body={"seen_version": 2})
    assert accepted.status_code == 200 and accepted.json()["accepted_version"] == 2
    # after acceptance, renter cannot withdraw; owner can change? no, only proposer of current version and only unanswered
    assert app_client.post(f"/contracts/{cid}/withdraw", owner["token"], body={"reason": "Too late"}).status_code == 409

    # refuse: another proposed contract refused by the renter; accept after refuse is a conflict
    c2 = propose_contract(app_client, owner["token"], renter["id"], machine["id"], "C-REF-001")
    refused = app_client.post(f"/contracts/{c2['id']}/refuse", renter["token"], body={"reason": "Rate too high"})
    assert refused.status_code == 200 and refused.json()["status"] == "refused"
    assert app_client.post(f"/contracts/{c2['id']}/accept", renter["token"], body={"seen_version": 1}).status_code == 409
    # owner cannot refuse their own proposal to bypass the renter
    c3 = propose_contract(app_client, owner["token"], renter["id"], machine["id"], "C-REF-002")
    assert app_client.post(f"/contracts/{c3['id']}/refuse", owner["token"], body={"reason": "Own"}).status_code == 403

    # withdraw: proposer withdraws unanswered contract; the other side is notified; takes no more work
    withdrawn = app_client.post(f"/contracts/{c3['id']}/withdraw", owner["token"], body={"reason": "Machine allocated elsewhere"})
    assert withdrawn.status_code == 200 and withdrawn.json()["status"] == "withdrawn"
    assert app_client.post(f"/contracts/{c3['id']}/counter", renter["token"], body={
        "rate_basis": "daily", "hire_start": "2024-03-01", "hire_end": "2024-03-05",
        "site_name": "X", "terms": "Y", "seen_version": 1}).status_code == 409
    assert app_client.post(f"/contracts/{c3['id']}/withdraw", owner["token"], body={"reason": "Again"}).status_code == 409


def test_contract_snapshot_invoice_and_close_rules(app_client, owner, add_renter):
    renter = add_renter("closecontract@example.com", name="Cleo", company_name="Cleo Hire")
    machine = make_machine(app_client, owner["token"], "EX-05-090", "excavator", 5, 100)
    make_rate(app_client, owner["token"], "excavator", hourly=120, daily=700, weekly=3500)
    contract = propose_contract(app_client, owner["token"], renter["id"], machine["id"], "C-CLOSE-001",
                                rate_basis="daily", hire_start="2024-03-01", hire_end="2024-03-08")
    # proposed contract can be administratively closed and the renter notified
    proposed2 = propose_contract(app_client, owner["token"], renter["id"], machine["id"], "C-CLOSE-002")
    closed_prop = app_client.post(f"/contracts/{proposed2['id']}/close", owner["token"], body={"reason": "Contract closed"})
    assert closed_prop.status_code == 200 and closed_prop.json()["status"] == "closed"
    assert app_client.post(f"/contracts/{proposed2['id']}/close", owner["token"], body={"reason": "Again"}).status_code == 409
    SINK.mailbox.clear()

    # accepted contract used for a booking + invoice
    assert app_client.post(f"/contracts/{contract['id']}/accept", renter["token"], body={"seen_version": 1}).status_code == 200
    booking = app_client.post("/bookings", owner["token"], body={
        "machine_id": machine["id"], "renter_id": renter["id"], "site_name": "North Shore Project",
        "expected_return_at": "2024-03-04T08:00:00+11:00"}).json()
    # while the booking is open the accepted contract cannot be closed
    assert app_client.post(f"/contracts/{contract['id']}/close", owner["token"], body={"reason": "Too early"}).status_code == 409
    assert app_client.post(f"/bookings/{booking['id']}/depart", owner["token"], body={
        "checked_out_at": "2024-03-02T08:00:00+11:00", "checkout_hour_meter": 100}).status_code == 200
    assert app_client.post(f"/bookings/{booking['id']}/check-in", owner["token"], body={
        "checkin_hour_meter": 150, "checked_in_at": "2024-03-04T08:00:00+11:00"}).status_code == 200
    invoice = app_client.post("/invoices", owner["token"], body={
        "invoice_number": "INV-CLOSE-001", "issue_date": "2024-03-05", "booking_id": booking["id"]})
    assert invoice.status_code == 200, invoice.text
    inv = invoice.json()
    # contract snapshot basis daily, 48 rental hours -> 2 days x 700 = 1400 + GST 140 = 1540
    assert inv["rate_basis"] == "daily" and inv["rate_source"] == "contract_snapshot"
    assert inv["line_quantity"] == 2.0 and inv["line_unit_rate"] == 700.0
    assert inv["hire_subtotal"] == 1400.0 and inv["gst_amount"] == 140.0 and inv["total_amount"] == 1540.0
    # unpaid invoice blocks closing the accepted contract
    unpaid = app_client.post(f"/contracts/{contract['id']}/close", owner["token"], body={"reason": "Has unpaid invoice"})
    assert unpaid.status_code == 409 and "unpaid invoice" in unpaid.text.lower()
    # renter cannot close
    assert app_client.post(f"/contracts/{contract['id']}/close", renter["token"], body={"reason": "x"}).status_code == 403
    # pay the invoice in full, then close works
    pay = app_client.post(f"/invoices/{inv['id']}/payments", owner["token"], body={
        "payment_date": "2024-03-06", "amount": 1540.0, "method": "bank_transfer", "reference": "TX-CLOSE-1"})
    assert pay.status_code == 200 and pay.json()["balance"] == 0.0
    closed = app_client.post(f"/contracts/{contract['id']}/close", owner["token"], body={"reason": "Contract closed"})
    assert closed.status_code == 200 and closed.json()["status"] == "closed"
    # closed contract takes no new work
    assert app_client.post(f"/contracts/{contract['id']}/close", owner["token"], body={"reason": "Again"}).status_code == 409


def test_contract_view_enforces_platform_currency(app_client, owner, add_renter, monkeypatch):
    renter = add_renter("currency@example.com", name="Cara", company_name="Currency Plant")
    machine = make_machine(app_client, owner["token"], "EX-05-CUR", "excavator", 5, 100)
    make_rate(app_client, owner["token"], "excavator")
    contract = propose_contract(app_client, owner["token"], renter["id"], machine["id"], "C-CUR-001")
    assert app_client.get(f"/contracts/{contract['id']}", owner["token"]).status_code == 200

    # PLATFORM_CURRENCY is acted on by every money view: a non-AUD setting is refused naming it,
    # on the contract view, the contract list and a new proposal alike.
    monkeypatch.setenv("PLATFORM_CURRENCY", "USD")
    for method, path, body in (
        ("GET", f"/contracts/{contract['id']}", None),
        ("GET", "/contracts", None),
        ("POST", "/contracts", {
            "contract_number": "C-CUR-002", "renter_id": renter["id"], "machine_id": machine["id"],
            "rate_basis": "daily", "hire_start": "2024-03-01", "hire_end": "2024-03-08",
            "site_name": "North Shore", "terms": "Dry hire."}),
    ):
        r = app_client.request(method, path, owner["token"], json=body) if body is not None else app_client.request(method, path, owner["token"])
        assert r.status_code == 409, f"{method} {path}: {r.status_code} {r.text}"
        assert "PLATFORM_CURRENCY" in r.text
    assert app_client.get("/contracts", owner["token"]).status_code == 409
    # nothing was stored while the currency was not AUD
    monkeypatch.setenv("PLATFORM_CURRENCY", "AUD")
    assert app_client.get("/contracts", owner["token"]).json()["count"] == 1
    # PLATFORM_COUNTRY is acted on too: a contract view outside Australia is refused naming it
    monkeypatch.setenv("PLATFORM_COUNTRY", "US")
    r = app_client.get(f"/contracts/{contract['id']}", owner["token"])
    assert r.status_code == 409 and "PLATFORM_COUNTRY" in r.text
    monkeypatch.setenv("PLATFORM_COUNTRY", "AU")
    assert app_client.get(f"/contracts/{contract['id']}", owner["token"]).status_code == 200
