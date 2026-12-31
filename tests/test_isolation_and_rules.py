"""Two shops kept apart, 404 cross-shop reads, role rules, duplicate tool
number, overlapping bookings, repair blocking, closed-hire immutability,
corrections, password bounds and staff-account rules."""

from __future__ import annotations

import base64
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from conftest import (
    MANAGER_PASSWORD, SETUP_CODE, STAFF_PASSWORD, WRONG_PASSWORD, add_staff, auth, book_tool, days, hand_out,
    make_customer, make_tool, open_shop, record_deposit, returned_hire, today,
)


def test_two_shops_are_isolated_everywhere(client):
    a = open_shop(client, shop_name="Shop A", manager_name="Amina", email="amina@example.com")
    b = open_shop(client, shop_name="Shop B", manager_name="Bahir", email="bahir@example.com")
    HA, HB = a["headers"], b["headers"]
    ca = make_customer(client, HA, name="Alice A", email="alice@example.com")
    ta = make_tool(client, HA, number="T-114", daily_price="50.00", deposit="300.00")
    ba = book_tool(client, HA, ca["customer_id"], ta["tool_id"])
    record_deposit(client, HA, ba["booking_id"])
    ha = hand_out(client, HA, ba["booking_id"])
    # Every read of shop A's record from shop B is 404, never 403 and never the record.
    assert client.get(f"/api/customers/{ca['customer_id']}", headers=HB).status_code == 404
    assert client.get(f"/api/tools/{ta['tool_id']}", headers=HB).status_code == 404
    assert client.get(f"/api/bookings/{ba['booking_id']}", headers=HB).status_code == 404
    assert client.get(f"/api/hires/{ha['hire_id']}", headers=HB).status_code == 404
    assert client.get(f"/api/hires/{ha['hire_id']}/agreement", headers=HB).status_code == 404
    assert client.get(f"/api/hires/{ha['hire_id']}/damages", headers=HB).status_code == 404
    assert client.get(f"/api/hires/{ha['hire_id']}/waivers", headers=HB).status_code == 404
    assert client.get(f"/api/hires/{ha['hire_id']}/corrections", headers=HB).status_code == 404
    assert client.post(f"/api/bookings/{ba['booking_id']}/deposit", json={"amount": "10.00"}, headers=HB).status_code == 404
    assert client.post(f"/api/bookings/{ba['booking_id']}/cancel", json={"reason": "x"}, headers=HB).status_code == 404
    assert client.post(f"/api/hires/{ha['hire_id']}/return", json={"return_date": days(0)}, headers=HB).status_code == 404
    # Lists and reports of B never include A's rows.
    assert client.get("/api/customers", headers=HB).json()["count"] == 0
    assert client.get("/api/tools", headers=HB).json()["count"] == 0
    assert client.get("/api/bookings", headers=HB).json()["count"] == 0
    assert client.get("/api/hires", headers=HB).json()["count"] == 0
    assert client.get("/api/staff", headers=HB).json()["count"] == 1
    # A's tool is not offered as free in B.
    free = client.get(f"/api/availability?from_date={days(1)}&to_date={days(3)}", headers=HB).json()
    assert free["count"] == 0
    # Chat in B does not see A's tool; A's own chat does.
    q = client.post("/api/chat/ask", json={"question": "Where is tool T-114?"}, headers=HB).json()
    assert q["known"] is False and not q["citations"]
    qa = client.post("/api/chat/ask", json={"question": "Where is tool T-114?"}, headers=HA).json()
    assert qa["known"] is True and any(c["type"] == "hire" for c in qa["citations"])
    # B's audit lists only its own entries.
    entries_b = client.get("/api/audit?limit=100", headers=HB).json()["entries"]
    assert entries_b and all(e["tenant_id"] == b["shop_id"] for e in entries_b)
    # The same tool number is allowed in another shop.
    tb = make_tool(client, HB, number="T-114", daily_price="60.00", deposit="400.00")
    assert tb["tool_id"] != ta["tool_id"]
    # Shop opening codes are needed for each shop; the same manager email cannot open two.
    r = client.post("/api/shops/open", json={"shop_name": "Other", "manager_name": "X", "manager_email": "amina@example.com", "manager_password": MANAGER_PASSWORD, "setup_code": SETUP_CODE})
    assert r.status_code == 409


def test_roles_rights_and_staff_account_rules(client):
    shop = open_shop(client)
    H = shop["headers"]
    counter = add_staff(client, H, name="Omar Counter", email="omar.counter@example.com", role="counter")
    workshop = add_staff(client, H, name="Wafa Workshop", email="wafa.workshop@example.com", role="workshop")
    # Counter can create customers and book, but cannot set prices, repair, write damage, approve, manage staff or read audit.
    cust = make_customer(client, counter["headers"], name="Counter Made", email="cm@example.com")
    tool = make_tool(client, H, number="T-500", daily_price="50.00", deposit="300.00")
    bk = book_tool(client, counter["headers"], cust["customer_id"], tool["tool_id"])
    assert client.post("/api/tools", data={"number": "T-501", "daily_price": "10.00", "deposit": "10.00"}, headers=counter["headers"]).status_code == 403
    assert client.post(f"/api/tools/{tool['tool_id']}/repairs", json={"reason": "x", "in_date": days(0)}, headers=counter["headers"]).status_code == 403
    assert client.get("/api/audit", headers=counter["headers"]).status_code == 403
    assert client.post("/api/staff", json={"name": "N", "email": "n@example.com", "role": "counter", "password": WRONG_PASSWORD}, headers=counter["headers"]).status_code == 403
    # Workshop can start a repair but cannot create customers, book or set prices.
    rep = client.post(f"/api/tools/{tool['tool_id']}/repairs", json={"reason": "Hydraulic leak", "in_date": days(0)}, headers=workshop["headers"])
    assert rep.status_code == 201, rep.text
    assert client.post("/api/customers", data={"name": "No", "phone": "1"}, headers=workshop["headers"]).status_code == 403
    assert client.post("/api/bookings", json={"customer_id": cust["customer_id"], "tool_id": tool["tool_id"], "from_date": days(0), "to_date": days(1)}, headers=workshop["headers"]).status_code == 403
    assert client.get("/api/customers", headers=workshop["headers"]).status_code == 403
    # Finish repair as workshop so the booking chain can proceed.
    fin = client.post(f"/api/repairs/{rep.json()['repair_id']}/finish", json={"out_date": days(0)}, headers=workshop["headers"])
    assert fin.status_code == 200 and fin.json()["status"] == "finished"
    # Workshop writes damage on a returned hire; manager must approve it.
    record_deposit(client, counter["headers"], bk["booking_id"])
    hire = hand_out(client, counter["headers"], bk["booking_id"], condition="clean")
    assert client.post(f"/api/hires/{hire['hire_id']}/return", json={"return_date": days(0)}, headers=counter["headers"]).status_code == 200
    assert client.post(f"/api/hires/{hire['hire_id']}/condition", data={"condition_note": "dented"}, files={"photo": ("r.png", b"sample-return-photo", "image/png")}, headers=counter["headers"]).status_code == 403
    assert client.post(f"/api/hires/{hire['hire_id']}/condition", data={"condition_note": "dented"}, files={"photo": ("r.png", b"sample-return-photo", "image/png")}, headers=workshop["headers"]).status_code == 200
    dmg = client.post(f"/api/hires/{hire['hire_id']}/damages", data={"description": "Dent", "cost_aed": "50.00"}, files={"photo": ("d.png", b"sample-damage-photo", "image/png")}, headers=workshop["headers"])
    assert dmg.status_code == 201
    did = dmg.json()["damage_id"]
    # Workshop cannot approve; manager approves the workshop's damage through the gate (not self-approval).
    assert client.post(f"/api/damages/{did}/approve", json={}, headers=workshop["headers"]).status_code == 403
    ok = client.post(f"/api/damages/{did}/approve", json={}, headers=H)
    assert ok.status_code == 200 and ok.json()["self_approved"] is False
    # Counter cannot approve.
    assert client.post(f"/api/damages/{did}/refuse", json={"reason": "x"}, headers=counter["headers"]).status_code == 403

    # Staff rules: fixed role set, duplicate e-mail refused naming email, role change, last manager guards.
    assert client.post("/api/staff", json={"name": "Bad Role", "email": "bad@example.com", "role": "owner", "password": WRONG_PASSWORD}, headers=H).status_code == 422
    dup = client.post("/api/staff", json={"name": "Dup", "email": counter["email"], "role": "counter", "password": WRONG_PASSWORD}, headers=H)
    assert dup.status_code == 409 and "email" in dup.text
    # The last manager cannot be closed or taken out of manager.
    assert client.post(f"/api/staff/{shop['user_id']}/close", json={"reason": "gone"}, headers=H).status_code == 409
    assert client.patch(f"/api/staff/{shop['user_id']}/role", json={"role": "counter"}, headers=H).status_code == 409
    # Change counter to workshop; it applies on the next request.
    changed = client.patch(f"/api/staff/{counter['user_id']}/role", json={"role": "workshop"}, headers=H)
    assert changed.status_code == 200 and changed.json()["role"] == "workshop"
    assert client.post("/api/customers", data={"name": "Now Workshop", "phone": "2"}, headers=counter["headers"]).status_code == 403
    # A role that decides over others is given only by someone who holds it.
    assert client.post("/api/staff", json={"name": "X", "email": "x@example.com", "role": "manager", "password": WRONG_PASSWORD}, headers=counter["headers"]).status_code == 403
    # Close the counter's account: cannot sign in, records stay with the name.
    closed = client.post(f"/api/staff/{counter['user_id']}/close", json={"reason": "Left the shop"}, headers=H)
    assert closed.status_code == 200 and closed.json()["status"] == "closed"
    assert client.post("/api/auth/sign-in", json={"email": counter["email"], "password": STAFF_PASSWORD}).status_code in (401, 403)
    assert client.get("/api/board", headers=counter["headers"]).status_code == 401
    staff_list = client.get("/api/staff", headers=H).json()
    row = next(s for s in staff_list["staff"] if s["user_id"] == counter["user_id"])
    assert row["status"] == "closed" and row["name"] == "Omar Counter"
    # A closed account cannot be changed.
    assert client.patch(f"/api/staff/{counter['user_id']}/role", json={"role": "counter"}, headers=H).status_code == 409
    # Records entered by the closed person stay (customer created by them is still readable).
    assert client.get(f"/api/customers/{cust['customer_id']}", headers=H).status_code == 200
    # A second manager can add staff and roles; the last manager still cannot be demoted.
    second = add_staff(client, H, name="Second Manager", email="second.manager@example.com", role="manager")
    new_counter = client.post("/api/staff", json={"name": "Third Person", "email": "third@example.com", "role": "counter", "password": STAFF_PASSWORD}, headers=second["headers"])
    assert new_counter.status_code == 201
    assert client.patch(f"/api/staff/{second['user_id']}/role", json={"role": "counter"}, headers=H).status_code == 200
    assert client.patch(f"/api/staff/{shop['user_id']}/role", json={"role": "counter"}, headers=H).status_code == 409
    # Another shop's staff is 404.
    b = open_shop(client, shop_name="Other", email="other.manager@example.com")
    assert client.post(f"/api/staff/{workshop['user_id']}/close", json={"reason": "x"}, headers=b["headers"]).status_code == 404
    assert client.patch(f"/api/staff/{workshop['user_id']}/role", json={"role": "counter"}, headers=b["headers"]).status_code == 404


def test_manager_self_approval_refused_when_another_manager_exists(client):
    shop = open_shop(client)
    H = shop["headers"]
    second_mgr = add_staff(client, H, name="Second Manager", email="second.manager@example.com", role="manager")
    info = returned_hire(client, H, tool_number="T-510", daily_price="50.00", deposit="300.00")
    hid = info["hire"]["hire_id"]
    dmg = client.post(f"/api/hires/{hid}/damages", data={"description": "Crack", "cost_aed": "100.00"}, files={"photo": ("d.png", b"sample-damage-photo", "image/png")}, headers=H)
    assert dmg.status_code == 201
    did = dmg.json()["damage_id"]
    own = client.post(f"/api/damages/{did}/approve", json={}, headers=H)
    assert own.status_code == 403 and "another active manager" in own.text
    other = client.post(f"/api/damages/{did}/approve", json={}, headers=second_mgr["headers"])
    assert other.status_code == 200 and other.json()["self_approved"] is False


def test_tool_number_unique_money_validation_and_retirement_rules(client):
    shop = open_shop(client)
    H = shop["headers"]
    tool = make_tool(client, H, number="T-114", daily_price="50.00", deposit="300.00")
    dup = client.post("/api/tools", data={"number": "T-114", "daily_price": "50.00", "deposit": "300.00"}, headers=H)
    assert dup.status_code == 409 and "number" in dup.text
    # Missing field is 422 naming the field.
    missing = client.post("/api/tools", data={"number": "T-115", "daily_price": "50.00"}, headers=H)
    assert missing.status_code == 422 and "deposit" in missing.text
    # Bad amounts are refused naming the field.
    for bad in ("0", "-5", "12.345", "USD 5", "abc"):
        r = client.post("/api/tools", data={"number": "T-116", "daily_price": bad, "deposit": "300.00"}, headers=H)
        assert r.status_code == 422 and "daily_price" in r.text, bad
    r = client.post("/api/tools", data={"number": "T-116", "daily_price": "50.00", "deposit": "0"}, headers=H)
    assert r.status_code == 422 and "deposit" in r.text
    # Change price is manager-only and snapshots stand.
    counter = add_staff(client, H)
    assert client.patch(f"/api/tools/{tool['tool_id']}", json={"daily_price": "55.00"}, headers=counter["headers"]).status_code == 403
    customer = make_customer(client, H)
    bk = book_tool(client, H, customer["customer_id"], tool["tool_id"], from_date=days(0), to_date=days(2))
    assert bk["daily_price"] == "50.00"
    upd = client.patch(f"/api/tools/{tool['tool_id']}", json={"daily_price": "70.00", "deposit": "350.00", "reason": "New season prices"}, headers=H)
    assert upd.status_code == 200 and upd.json()["daily_price"] == "70.00" and upd.json()["deposit"] == "350.00"
    # The existing booking snapshot stands; a later booking uses the new price.
    assert client.get(f"/api/bookings/{bk['booking_id']}", headers=H).json()["daily_price"] == "50.00"
    customer2 = make_customer(client, H, name="Second Customer", phone="+971509999999", email="c2@example.com")
    bk2 = book_tool(client, H, customer2["customer_id"], tool["tool_id"], from_date=days(5), to_date=days(6))
    assert bk2["daily_price"] == "70.00" and bk2["deposit_due"] == "350.00"
    dup_change = client.patch(f"/api/tools/{tool['tool_id']}", json={"number": "T-999"}, headers=H)
    assert dup_change.status_code == 200
    other = make_tool(client, H, number="T-115")
    assert client.patch(f"/api/tools/{other['tool_id']}", json={"number": "T-999"}, headers=H).status_code == 409
    # Retire refused while a future booking exists; free tool retires and is never offered as free again.
    assert client.post(f"/api/tools/{tool['tool_id']}/retire", json={"reason": "end of life"}, headers=H).status_code == 409
    free_before = client.get(f"/api/availability?from_date={days(1)}&to_date={days(1)}", headers=H).json()
    assert any(t["tool_id"] == other["tool_id"] for t in free_before["free_tools"])
    retired = client.post(f"/api/tools/{other['tool_id']}/retire", json={"reason": "Old model"}, headers=H)
    assert retired.status_code == 200 and retired.json()["status"] == "retired"
    free_after = client.get(f"/api/availability?from_date={days(1)}&to_date={days(1)}", headers=H).json()
    assert all(t["tool_id"] != other["tool_id"] for t in free_after["free_tools"])
    assert client.post(f"/api/tools/{other['tool_id']}/retire", json={"reason": "again"}, headers=H).status_code == 409
    # Fixed-set filter refuses a value outside the set with 422.
    assert client.get("/api/tools?status=bogus", headers=H).status_code == 422


def test_booking_overlap_repair_and_customer_rules(client):
    shop = open_shop(client)
    H = shop["headers"]
    cust1 = make_customer(client, H, name="Cust One", email="one@example.com")
    cust2 = make_customer(client, H, name="Cust Two", phone="+971502222222", email="two@example.com")
    tool = make_tool(client, H, number="T-600")
    first = book_tool(client, H, cust1["customer_id"], tool["tool_id"], from_date=days(1), to_date=days(4))
    overlap = client.post("/api/bookings", json={"customer_id": cust2["customer_id"], "tool_id": tool["tool_id"], "from_date": days(3), "to_date": days(6)}, headers=H)
    assert overlap.status_code == 409 and (days(3) in overlap.text and days(4) in overlap.text)
    assert client.get("/api/bookings", headers=H).json()["count"] == 1
    # from after to refused 422 naming the field.
    bad = client.post("/api/bookings", json={"customer_id": cust1["customer_id"], "tool_id": tool["tool_id"], "from_date": days(5), "to_date": days(2)}, headers=H)
    assert bad.status_code == 422 and "from_date" in bad.text
    # Missing field names it.
    miss = client.post("/api/bookings", json={"customer_id": cust1["customer_id"], "tool_id": tool["tool_id"], "from_date": days(1)}, headers=H)
    assert miss.status_code == 422 and "to_date" in miss.text
    # Availability excludes the booked days and never shows the tool as free on a promised day.
    avail = client.get(f"/api/availability?from_date={days(2)}&to_date={days(2)}", headers=H).json()
    assert avail["count"] == 0
    avail_free = client.get(f"/api/availability?from_date={days(7)}&to_date={days(8)}", headers=H).json()
    assert avail_free["count"] == 1

    # Repair blocks booking and hand-out but does not cancel the booking silently.
    rep = client.post(f"/api/tools/{tool['tool_id']}/repairs", json={"reason": "Hydraulic leak", "in_date": days(0)}, headers=H)
    assert rep.status_code == 201 and rep.json()["status"] == "open"
    assert client.post(f"/api/tools/{tool['tool_id']}/repairs", json={"reason": "again", "in_date": days(0)}, headers=H).status_code == 409
    assert client.get(f"/api/bookings/{first['booking_id']}", headers=H).json()["status"] == "booked"
    record_deposit(client, H, first["booking_id"])
    blocked = client.post(f"/api/bookings/{first['booking_id']}/hand-out", data={"condition_note": "x"}, files={"photo": ("h.png", b"sample", "image/png")}, headers=H)
    assert blocked.status_code == 409 and "repair" in blocked.text.lower()
    other_book = client.post("/api/bookings", json={"customer_id": cust2["customer_id"], "tool_id": tool["tool_id"], "from_date": days(8), "to_date": days(9)}, headers=H)
    assert other_book.status_code == 409
    # A repair out date before the in date or in the future is refused 422.
    rid = rep.json()["repair_id"]
    assert client.post(f"/api/repairs/{rid}/finish", json={"out_date": days(-1)}, headers=H).status_code == 422
    assert client.post(f"/api/repairs/{rid}/finish", json={"out_date": days(2)}, headers=H).status_code == 422
    assert client.post(f"/api/repairs/{rid}/finish", json={"out_date": days(0), "note": "Seal replaced"}, headers=H).status_code == 200
    assert client.post(f"/api/repairs/{rid}/finish", json={"out_date": days(0)}, headers=H).status_code == 409
    # After the repair finishes, the booking can be handed out.
    hire = hand_out(client, H, first["booking_id"])
    assert hire["status"] == "out"
    # The tool is now out: no booking while an open hire exists; a second hand-out refused.
    out_book = client.post("/api/bookings", json={"customer_id": cust2["customer_id"], "tool_id": tool["tool_id"], "from_date": days(10), "to_date": days(11)}, headers=H)
    assert out_book.status_code == 409 and "open hire" in out_book.text.lower()
    # Repairs history keeps both days and who set them.
    reps = client.get(f"/api/tools/{tool['tool_id']}/repairs", headers=H).json()
    assert reps["count"] == 1 and reps["repairs"][0]["out_date"] == days(0) and reps["repairs"][0]["started_by"] == shop["user_id"]

    # Closed customer takes no new booking; history stays readable.
    customer = make_customer(client, H, name="Closable", phone="+971503333333", email="closable@example.com")
    assert client.post(f"/api/customers/{customer['customer_id']}/close", json={"reason": "No longer hiring"}, headers=H).status_code == 200
    closed_book = client.post("/api/bookings", json={"customer_id": customer["customer_id"], "tool_id": tool["tool_id"], "from_date": days(12), "to_date": days(13)}, headers=H)
    assert closed_book.status_code == 409 and "closed" in closed_book.text
    assert client.get(f"/api/customers/{customer['customer_id']}", headers=H).json()["status"] == "closed"


def test_cancel_booking_before_hand_out_returns_deposit_once(client):
    shop = open_shop(client)
    H = shop["headers"]
    customer = make_customer(client, H, email="cancel@example.com")
    tool = make_tool(client, H, number="T-610")
    bk = book_tool(client, H, customer["customer_id"], tool["tool_id"])
    record_deposit(client, H, bk["booking_id"], "300.00")
    cancelled = client.post(f"/api/bookings/{bk['booking_id']}/cancel", json={"reason": "Customer changed plan"}, headers=H)
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "cancelled" and cancelled.json()["deposit_returned_amount"] == "300.00"
    b = client.get(f"/api/bookings/{bk['booking_id']}", headers=H).json()
    assert b["status"] == "cancelled" and b["deposit_taken_amount"] is None and b["cancel_reason"] == "Customer changed plan"
    assert client.post(f"/api/bookings/{bk['booking_id']}/cancel", json={"reason": "again"}, headers=H).status_code == 409
    assert client.post(f"/api/bookings/{bk['booking_id']}/deposit", json={"amount": "300.00"}, headers=H).status_code == 409
    assert client.post(f"/api/bookings/{bk['booking_id']}/hand-out", data={"condition_note": "x"}, files={"photo": ("h.png", b"sample", "image/png")}, headers=H).status_code == 409
    # A booked deposit cannot be taken twice.
    bk2 = book_tool(client, H, customer["customer_id"], tool["tool_id"], from_date=days(8), to_date=days(9))
    assert client.post(f"/api/bookings/{bk2['booking_id']}/deposit", json={"amount": "300.00"}, headers=H).status_code == 200
    assert client.post(f"/api/bookings/{bk2['booking_id']}/deposit", json={"amount": "300.00"}, headers=H).status_code == 409


def test_concurrent_overlapping_bookings_yield_one_booking(client):
    shop = open_shop(client)
    H = shop["headers"]
    c1 = make_customer(client, H, name="One", email="one@example.com")
    c2 = make_customer(client, H, name="Two", phone="+971504444444", email="two@example.com")
    tool = make_tool(client, H, number="T-620")

    def attempt(customer_id):
        return client.post("/api/bookings", json={"customer_id": customer_id, "tool_id": tool["tool_id"], "from_date": days(1), "to_date": days(3)}, headers=H)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, [c1["customer_id"], c2["customer_id"]]))
    codes = sorted(r.status_code for r in results)
    assert codes == [201, 409], codes
    refused = next(r for r in results if r.status_code == 409)
    assert "days now stand" in refused.text or "already booked" in refused.text
    assert client.get("/api/bookings", headers=H).json()["count"] == 1


def test_damage_cost_change_refusal_evidence_and_condition_corrections(client):
    shop = open_shop(client)
    H = shop["headers"]
    info = returned_hire(client, H, tool_number="T-630", daily_price="50.00", deposit="300.00", to_date=days(2))
    hid = info["hire"]["hire_id"]
    counter = add_staff(client, H)
    assert client.post(f"/api/hires/{hid}/return-condition/correct", json={"new_condition": "x", "reason": "y"}, headers=counter["headers"]).status_code == 403
    # Pre-close condition corrections append rows and the last counts.
    c1 = client.post(f"/api/hires/{hid}/return-condition/correct", json={"new_condition": "Minor paint scuff only", "reason": "Noted against wrong tool"}, headers=H)
    assert c1.status_code == 200 and c1.json()["return_condition"] == "Minor paint scuff only"
    c2 = client.post(f"/api/hires/{hid}/return-condition/correct", json={"new_condition": "Clean, one small scratch", "reason": "Second look"}, headers=H)
    assert c2.status_code == 200 and c2.json()["return_condition"] == "Clean, one small scratch"
    hc = client.post(f"/api/hires/{hid}/handout-condition/correct", json={"new_condition": "Small existing chip on handle", "reason": "Condition missed at counter"}, headers=H)
    assert hc.status_code == 200 and hc.json()["hand_out_condition"] == "Small existing chip on handle"
    h = client.get(f"/api/hires/{hid}", headers=H).json()
    assert h["return_condition"] == "Clean, one small scratch" and h["hand_out_condition"] == "Small existing chip on handle"
    corr = client.get(f"/api/hires/{hid}/corrections", headers=H).json()
    rc = [c for c in corr["corrections"] if c["field"] == "return_condition"]
    assert len(rc) == 2 and rc[0]["status"] == "superseded" and rc[1]["status"] == "effective"
    assert rc[1]["old_value"] == "Minor paint scuff only"

    # Damage written, approved, then cost changed: old approval no longer holds; it is pending again.
    dmg = client.post(f"/api/hires/{hid}/damages", data={"description": "Dented casing", "cost_aed": "400.00"}, files={"photo": ("d.png", b"sample-damage-photo", "image/png")}, headers=H).json()
    did = dmg["damage_id"]
    assert client.post(f"/api/damages/{did}/approve", json={}, headers=H).json()["charged_amount"] == "400.00"
    changed = client.patch(f"/api/damages/{did}/cost", json={"cost_aed": "450.00", "reason": "Parts price revised"}, headers=H)
    assert changed.status_code == 200 and changed.json()["status"] == "pending" and changed.json()["version"] == 2
    # The earlier approval is superseded: nothing is charged until the manager approves again.
    h_mid = client.get(f"/api/hires/{hid}", headers=H).json()
    assert h_mid["damage_total"] == "0.00"
    assert client.post(f"/api/hires/{hid}/settle", headers=H).status_code == 409
    versions = client.get(f"/api/hires/{hid}/damages", headers=H).json()["damages"][0]["versions"]
    assert [v["version"] for v in versions] == [1, 2] and versions[0]["approved_by"] == shop["user_id"] and versions[1]["status"] == "pending"
    # Evidence on the pending damage adds a new pending version without editing old rows.
    ev = client.post(f"/api/damages/{did}/evidence", data={"note": "Second close-up of dent"}, files={"photo": ("e.png", b"sample-damage-extra", "image/png")}, headers=H)
    assert ev.status_code == 200 and ev.json()["version"] == 3 and ev.json()["file_id"]
    # New approval makes the new cost count.
    again = client.post(f"/api/damages/{did}/approve", json={"note": "OK at new cost"}, headers=H)
    assert again.status_code == 200 and again.json()["charged_amount"] == "450.00"
    h_after = client.get(f"/api/hires/{hid}", headers=H).json()
    assert h_after["damage_total"] == "450.00"
    # A second damage refused charges nothing and stays on record.
    d2 = client.post(f"/api/hires/{hid}/damages", data={"description": "Wear", "cost_aed": "20.00"}, files={"photo": ("d2.png", b"sample-damage-photo", "image/png")}, headers=H).json()
    ref = client.post(f"/api/damages/{d2['damage_id']}/refuse", json={"reason": "Wear consistent with normal use"}, headers=H)
    assert ref.status_code == 200 and ref.json()["status"] == "refused"
    assert client.post(f"/api/damages/{d2['damage_id']}/approve", json={}, headers=H).status_code == 409
    assert client.patch(f"/api/damages/{d2['damage_id']}/cost", json={"cost_aed": "30.00", "reason": "x"}, headers=H).status_code == 409
    h_final = client.get(f"/api/hires/{hid}", headers=H).json()
    assert h_final["damage_total"] == "450.00"
    assert client.get(f"/api/hires/{hid}/damages", headers=H).json()["count"] == 2


def test_post_close_damage_correction_becomes_owed_only_after_approval(client):
    shop = open_shop(client)
    H = shop["headers"]
    info = returned_hire(client, H, tool_number="T-640", daily_price="40.00", deposit="300.00", to_date=days(2))
    hid = info["hire"]["hire_id"]
    assert client.post(f"/api/hires/{hid}/settle", headers=H).status_code == 200  # refund 174.00
    assert client.post(f"/api/hires/{hid}/close", headers=H).status_code == 200
    before = client.get(f"/api/hires/{hid}", headers=H).json()
    assert before["owed_amount"] == "0.00" and before["deposit_refunded_amount"] == "174.00"
    corr = client.post(
        f"/api/hires/{hid}/corrections/damage",
        data={"description": "Hairline crack found after close", "cost_aed": "100.00", "reason": "Damage found after return receipt"},
        files={"photo": ("late.png", b"sample-late-damage", "image/png")},
        headers=H,
    )
    assert corr.status_code == 201, corr.text
    body = corr.json()
    assert body["status"] == "pending_approval" and body["correction_id"] and body["damage_id"]
    pending = client.get(f"/api/hires/{hid}", headers=H).json()
    assert pending["owed_amount"] == "0.00" and pending["damage_total"] == "0.00"  # nothing counts until approved
    corrections = client.get(f"/api/hires/{hid}/corrections", headers=H).json()["corrections"]
    assert any(c["status"] == "pending_approval" and c["field"] == "damage_cost" for c in corrections)
    approved = client.post(f"/api/damages/{body['damage_id']}/approve", json={}, headers=H)
    assert approved.status_code == 200 and approved.json()["charged_amount"] == "100.00"
    after = client.get(f"/api/hires/{hid}", headers=H).json()
    assert after["damage_total"] == "100.00"
    assert after["owed_amount"] == "100.00" and after["owed_remaining"] == "100.00"
    assert after["deposit_refunded_amount"] == "174.00"  # never clawed back
    corrections2 = client.get(f"/api/hires/{hid}/corrections", headers=H).json()["corrections"]
    assert any(c["status"] == "effective" and c["field"] == "damage_cost" for c in corrections2)
    # Correction routes after close are the only door: pre-close condition correction now refused.
    assert client.post(f"/api/hires/{hid}/return-condition/correct", json={"new_condition": "x", "reason": "y"}, headers=H).status_code == 409
    # A hire-field correction on a closed hire reissues the receipt and keeps the old value.
    c = client.post(f"/api/hires/{hid}/corrections", json={"field": "due_date", "new_date": days(3), "reason": "Due date was entered wrong"}, headers=H)
    assert c.status_code == 201 and c.json()["status"] == "effective"
    c2 = client.post(f"/api/hires/{hid}/corrections", json={"field": "due_date", "new_date": days(4), "reason": "Last correction counts"}, headers=H)
    assert c2.status_code == 201 and c2.json()["old_value"] == days(3)
    all_c = client.get(f"/api/hires/{hid}/corrections", headers=H).json()["corrections"]
    rcs = [x for x in all_c if x["field"] == "due_date"]
    assert len(rcs) == 2 and rcs[0]["status"] == "superseded" and rcs[1]["status"] == "effective"
    h = client.get(f"/api/hires/{hid}", headers=H).json()
    assert str(h["due_date"]) == days(4)
    # Same-value correction refused.
    same = client.post(f"/api/hires/{hid}/corrections", json={"field": "due_date", "new_date": days(4), "reason": "same"}, headers=H)
    assert same.status_code == 422


def test_close_lost_retires_tool_and_shows_owed(client):
    shop = open_shop(client)
    H = shop["headers"]
    counter = add_staff(client, H)
    customer = make_customer(client, H)
    tool = make_tool(client, H, number="T-650", daily_price="50.00", deposit="100.00")
    bk = book_tool(client, H, customer["customer_id"], tool["tool_id"], from_date=days(0), to_date=days(4))
    record_deposit(client, H, bk["booking_id"], "100.00")
    hire = hand_out(client, H, bk["booking_id"])
    hid = hire["hire_id"]
    # Counter cannot close as lost; future lost_date refused.
    assert client.post(f"/api/hires/{hid}/close-lost", json={"lost_date": days(0), "reason": "lost"}, headers=counter["headers"]).status_code == 403
    assert client.post(f"/api/hires/{hid}/close-lost", json={"lost_date": days(2), "reason": "lost"}, headers=H).status_code == 422
    # The hire stays open with late days running; nothing closes it silently.
    assert client.get(f"/api/hires/{hid}", headers=H).json()["status"] == "out"
    lost = client.post(f"/api/hires/{hid}/close-lost", json={"lost_date": days(0), "reason": "Customer unreachable, tool lost"}, headers=H)
    assert lost.status_code == 200, lost.text
    body = lost.json()
    assert body["status"] == "closed_lost" and body["tool_status"] == "retired" and body["receipt_document_id"]
    # 5 days * 50 = 250 net, 12.50 VAT = 262.50; deposit 100 -> owed 162.50.
    assert body["owed_amount"] == "162.50" and body["deposit_refunded_amount"] == "0.00"
    h = client.get(f"/api/hires/{hid}", headers=H).json()
    assert h["status"] == "closed_lost" and h["lost_date"] == days(0)
    t = client.get(f"/api/tools/{tool['tool_id']}", headers=H).json()
    assert t["status"] == "retired"
    # Closed-lost takes no new work and keeps owed until paid or written off.
    assert client.post(f"/api/hires/{hid}/return", json={"return_date": days(0)}, headers=H).status_code == 409
    pay = client.post(f"/api/hires/{hid}/owed-payments", json={"amount": "162.50"}, headers=H)
    assert pay.status_code == 200 and pay.json()["owed_remaining"] == "0.00"


def test_file_serving_kind_from_bytes_and_nosniff(client):
    shop = open_shop(client)
    H = shop["headers"]
    # Text bytes uploaded as an "id.png": kind from content, served as a nosniff attachment.
    customer = make_customer(client, H, with_photo=True, photo=b"sample-id-file")
    cust = client.get(f"/api/customers/{customer['customer_id']}", headers=H).json()
    fid = cust["current_id_photo_file_id"]
    # The declared reply is JSON: inline is false and content_type is octet-stream.
    r = client.get(f"/api/files/{fid}", headers=H)
    assert r.status_code == 200
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["content-disposition"].startswith("attachment")
    body = r.json()
    assert body["inline"] is False
    assert body["content_type"].startswith("application/octet-stream")
    assert base64.b64decode(body["file"]) == b"sample-id-file"
    # A client that asks for the raw media type gets the original bytes.
    raw = client.get(f"/api/files/{fid}", headers={**H, "Accept": "application/octet-stream"})
    assert raw.status_code == 200
    assert raw.headers["x-content-type-options"] == "nosniff"
    assert raw.headers["content-disposition"].startswith("attachment")
    assert raw.headers["content-type"].startswith("application/octet-stream")
    assert raw.headers.get("x-inline") == "false" and raw.headers.get("inline") == "false"
    assert raw.content == b"sample-id-file"
    # A real PNG signature is served inline as image/png.
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
    up = client.post(f"/api/customers/{customer['customer_id']}/id-photos", files={"photo": ("real.png", png, "image/png")}, headers=H)
    assert up.status_code == 200 and up.json()["is_image"] is True
    r2 = client.get(f"/api/files/{up.json()['file_id']}", headers=H)
    assert r2.headers["content-disposition"].startswith("inline")
    assert r2.headers["x-content-type-options"] == "nosniff"
    assert r2.json()["inline"] is True and r2.json()["content_type"] == "image/png"
    raw2 = client.get(f"/api/files/{up.json()['file_id']}", headers={**H, "Accept": "image/png"})
    assert raw2.headers["content-type"] == "image/png" and raw2.headers["content-disposition"].startswith("inline")
    assert raw2.headers.get("x-inline") == "true"
    assert raw2.content == png
    # A BMP is not one of the four safe raster kinds: it is served as a nosniff attachment.
    bmp = b"BM" + b"\x00" * 40
    up_bmp = client.post(f"/api/customers/{customer['customer_id']}/id-photos", files={"photo": ("pic.bmp", bmp, "image/bmp")}, headers=H)
    assert up_bmp.status_code == 200 and up_bmp.json()["is_image"] is False
    r_bmp = client.get(f"/api/files/{up_bmp.json()['file_id']}", headers=H)
    assert r_bmp.headers["content-disposition"].startswith("attachment")
    assert r_bmp.json()["inline"] is False
    assert r_bmp.headers["x-content-type-options"] == "nosniff"
    # Another shop cannot fetch the file.
    b = open_shop(client, shop_name="B", email="b.manager@example.com")
    assert client.get(f"/api/files/{fid}", headers=b["headers"]).status_code == 404
    # The older photo stays on the record.
    assert len(client.get(f"/api/customers/{customer['customer_id']}", headers=H).json()["id_photos"]) == 3


def test_file_route_reports_inline_flag_in_declared_reply(client):
    shop = open_shop(client)
    H = shop["headers"]
    customer = make_customer(client, H, with_photo=True, photo=b"sample-id-file")
    fid = client.get(f"/api/customers/{customer['customer_id']}", headers=H).json()["current_id_photo_file_id"]
    # The stored upload is not a safe raster image: attachment and inline=false
    # in the declared reply even when the caller sends no Accept header at all.
    r = client.get(f"/api/files/{fid}", headers=H)
    assert r.status_code == 200
    assert r.headers["content-disposition"].startswith("attachment")
    assert r.headers["x-content-type-options"] == "nosniff"
    body = r.json()
    assert body["inline"] is False
    assert body["content_type"] == "application/octet-stream"
    assert body["filename"] == "id.png"
    assert base64.b64decode(body["file_base64"]) == b"sample-id-file"
    # A client that asks for JSON gets the same declared reply.
    asked = client.get(f"/api/files/{fid}", headers={**H, "Accept": "application/json"})
    assert asked.status_code == 200 and asked.headers["content-type"].startswith("application/json")
    asked_body = asked.json()
    assert asked_body["inline"] is False and asked_body["content_type"] == "application/octet-stream"
    assert asked_body["filename"] == "id.png"
    assert base64.b64decode(asked_body["file"]) == b"sample-id-file"
    # A safe raster image is inline and says so.
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24
    up = client.post(f"/api/customers/{customer['customer_id']}/id-photos", files={"photo": ("real.png", png, "image/png")}, headers=H)
    assert up.status_code == 200
    fid2 = up.json()["file_id"]
    r2 = client.get(f"/api/files/{fid2}", headers=H)
    assert r2.headers["content-disposition"].startswith("inline")
    body2 = r2.json()
    assert body2["inline"] is True and body2["content_type"] == "image/png"
    assert base64.b64decode(body2["file"]) == png


def test_missing_required_fields_and_fixed_sets_name_the_field(client):
    shop = open_shop(client)
    H = shop["headers"]
    r = client.post("/api/customers", data={"name": "NoPhone"}, headers=H)
    assert r.status_code == 422 and "phone" in r.text
    r = client.post("/api/customers", data={"phone": "+971500000000"}, headers=H)
    assert r.status_code == 422 and "name" in r.text
    assert client.get("/api/customers", headers=H).json()["count"] == 0  # nothing partial stored
    assert client.get("/api/hires?status=bogus", headers=H).status_code == 422
    assert client.get("/api/bookings?status=bogus", headers=H).status_code == 422
    tool = make_tool(client, H, number="T-660")
    cust = make_customer(client, H)
    bk = book_tool(client, H, cust["customer_id"], tool["tool_id"])
    record_deposit(client, H, bk["booking_id"])
    hire = hand_out(client, H, bk["booking_id"])
    assert client.post(f"/api/hires/{hire['hire_id']}/corrections", json={"field": "colour", "new_text": "red", "reason": "x"}, headers=H).status_code == 422
    assert client.post(f"/api/hires/{hire['hire_id']}/corrections", json={"field": "return_date", "new_date": days(0)}, headers=H).status_code == 422
    assert client.post(f"/api/hires/{hire['hire_id']}/return", json={"return_date": days(5)}, headers=H).status_code == 422  # future
    assert client.post(f"/api/hires/{hire['hire_id']}/return", json={"return_date": days(-2)}, headers=H).status_code == 422  # before hand-out
    assert client.get("/api/availability", headers=H).status_code == 422


def test_remaining_routes_customer_change_tool_photo_booking_days_and_damage_correction(client):
    shop = open_shop(client)
    H = shop["headers"]
    cust = make_customer(client, H, name="Original Name", phone="+971501111111", email="orig@example.com")
    # PATCH /api/customers/{id}: corrects name, phone and e-mail; old values go to audit.
    changed = client.patch(f"/api/customers/{cust['customer_id']}", json={"name": "Corrected Name", "phone": "+971502222222", "email": "new@example.com"}, headers=H)
    assert changed.status_code == 200 and changed.json()["name"] == "Corrected Name" and changed.json()["email"] == "new@example.com"
    assert client.get(f"/api/customers/{cust['customer_id']}", headers=H).json()["phone"] == "+971502222222"
    # Missing required field on customer change names it.
    bad = client.patch(f"/api/customers/{cust['customer_id']}", json={"name": "Only Name"}, headers=H)
    assert bad.status_code == 422 and "phone" in bad.text
    entries = client.get("/api/audit?limit=100", headers=H).json()["entries"]
    assert any(e["action"] == "customer.changed" and e["details"].get("field") == "name" and e["details"].get("old") == "Original Name" for e in entries)

    # POST /api/tools/{id}/photo stores a new photo file and keeps the old one in history.
    tool = make_tool(client, H, number="T-700", with_photo=True, photo=b"sample-tool-file")
    first_photo = tool["photo_file_id"]
    up = client.post(f"/api/tools/{tool['tool_id']}/photo", files={"photo": ("tool-new.png", b"sample-tool-photo", "image/png")}, headers=H)
    assert up.status_code == 200 and up.json()["file_id"] and up.json()["file_id"] != first_photo
    assert client.get(f"/api/tools/{tool['tool_id']}", headers=H).json()["photo_file_id"] == up.json()["file_id"]
    assert client.get(f"/api/files/{first_photo}", headers=H).status_code == 200

    # PATCH /api/bookings/{id}/days before hand-out; refused after hand-out; refused on a taken day.
    other = make_tool(client, H, number="T-701")
    bk = book_tool(client, H, cust["customer_id"], tool["tool_id"], from_date=days(0), to_date=days(2))
    moved = client.patch(f"/api/bookings/{bk['booking_id']}/days", json={"from_date": days(1), "to_date": days(3)}, headers=H)
    assert moved.status_code == 200 and moved.json()["from_date"] == days(1) and moved.json()["to_date"] == days(3)
    bk2 = book_tool(client, H, cust["customer_id"], tool["tool_id"], from_date=days(5), to_date=days(6))
    clash = client.patch(f"/api/bookings/{bk2['booking_id']}/days", json={"from_date": days(2), "to_date": days(4)}, headers=H)
    assert clash.status_code == 409 and days(2) in clash.text and days(3) in clash.text
    record_deposit(client, H, bk["booking_id"])
    hire = hand_out(client, H, bk["booking_id"])
    after = client.patch(f"/api/bookings/{bk['booking_id']}/days", json={"from_date": days(2), "to_date": days(4)}, headers=H)
    assert after.status_code == 409 and "hire correction" in after.text.lower()
    hid = hire["hire_id"]
    assert client.post(f"/api/hires/{hid}/return", json={"return_date": days(0)}, headers=H).status_code == 200
    assert client.post(f"/api/hires/{hid}/condition", data={"condition_note": "check"}, files={"photo": ("r.png", b"sample-return-photo", "image/png")}, headers=H).status_code == 200

    # Only workshop staff or a manager may correct the condition before close.
    counter = add_staff(client, H)
    assert client.post(f"/api/hires/{hid}/return-condition/correct", json={"new_condition": "x", "reason": "y"}, headers=counter["headers"]).status_code == 403

    # POST /api/damages/{id}/corrections while the damage is still pending: new pending version, counts only after approval.
    dmg = client.post(f"/api/hires/{hid}/damages", data={"description": "Scratch", "cost_aed": "60.00"}, files={"photo": ("d.png", b"sample-damage-photo", "image/png")}, headers=H).json()
    corr = client.post(f"/api/damages/{dmg['damage_id']}/corrections", json={"cost_aed": "75.00", "reason": "Parts quote corrected"}, headers=H)
    assert corr.status_code == 201, corr.text
    assert corr.json()["status"] == "pending_approval" and corr.json()["cost_aed"] == "75.00" and corr.json()["version"] == 2
    mid = client.get(f"/api/hires/{hid}", headers=H).json()
    assert mid["damage_total"] == "0.00"  # pending until approved
    approved = client.post(f"/api/damages/{dmg['damage_id']}/approve", json={}, headers=H)
    assert approved.status_code == 200 and approved.json()["charged_amount"] == "75.00"
    assert client.get(f"/api/hires/{hid}", headers=H).json()["damage_total"] == "75.00"
    corrs = client.get(f"/api/hires/{hid}/corrections", headers=H).json()["corrections"]
    assert any(c["damage_id"] == dmg["damage_id"] and c["status"] == "effective" and c["new_value"] == "75.00" for c in corrs)


def test_booking_still_out_on_late_hire_blocks_next_hand_out_and_expiry(client, monkeypatch):
    from app import clock

    shop = open_shop(client)
    H = shop["headers"]
    cust = make_customer(client, H)
    tool = make_tool(client, H, number="T-710", daily_price="50.00", deposit="300.00")
    b1 = book_tool(client, H, cust["customer_id"], tool["tool_id"], from_date=days(0), to_date=days(1))
    b2 = book_tool(client, H, cust["customer_id"], tool["tool_id"], from_date=days(3), to_date=days(4))
    record_deposit(client, H, b1["booking_id"])
    record_deposit(client, H, b2["booking_id"])
    hire = hand_out(client, H, b1["booking_id"])
    assert hire["status"] == "out"
    # Advance the shop-local day to when b2 is due out while the tool is still out and late.
    real_today = clock.today()
    later = real_today + timedelta(days=3)
    monkeypatch.setattr(clock, "today", lambda: later)
    board = client.get("/api/board", headers=H).json()
    item = next(h for h in board["hand_outs_today"] if h["booking_id"] == b2["booking_id"])
    assert item["can_hand_out"] is False and "open hire" in item["block_reason"]
    assert any(r["hire_id"] == hire["hire_id"] and r["late_days"] == 2 for r in board["late_returns"])
    refused = client.post(f"/api/bookings/{b2['booking_id']}/hand-out", data={"condition_note": "ok"}, files={"photo": ("h.png", b"sample", "image/png")}, headers=H)
    assert refused.status_code == 409 and refused.json()["detail"] == item["block_reason"]
    # The booking is kept, not cancelled by itself.
    assert client.get(f"/api/bookings/{b2['booking_id']}", headers=H).json()["status"] == "booked"
    # An expired booking is shown as expired and cannot be handed out or cancelled.
    tool2 = make_tool(client, H, number="T-711")
    expired = client.post("/api/bookings", json={"customer_id": cust["customer_id"], "tool_id": tool2["tool_id"], "from_date": days(-2), "to_date": days(-1)}, headers=H)
    assert expired.status_code == 201
    eid = expired.json()["booking_id"]
    assert client.get(f"/api/bookings/{eid}", headers=H).json()["status"] == "expired"
    listed = client.get("/api/bookings?status=expired", headers=H).json()
    assert any(b["booking_id"] == eid for b in listed["bookings"])
    assert client.post(f"/api/bookings/{eid}/hand-out", data={"condition_note": "x"}, files={"photo": ("h.png", b"sample", "image/png")}, headers=H).status_code == 409
    assert client.post(f"/api/bookings/{eid}/cancel", json={"reason": "x"}, headers=H).status_code == 409
