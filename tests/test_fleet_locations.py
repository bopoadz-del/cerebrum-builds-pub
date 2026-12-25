"""Fleet register and machine locations over a contract chain and two renters."""

from __future__ import annotations

import pytest

from conftest import make_machine, make_rate, propose_contract


def test_machine_register_lifecycle_fixed_sets_and_uniqueness(app_client, owner):
    ex = make_machine(app_client, owner["token"], "EX-05-001", "excavator", 5, 1200.5, "Sydney Yard")
    assert ex["status"] == "available" and ex["machine_class"] == "excavator" and ex["size_tonnes"] == 5.0

    # duplicate fleet_ref refused naming the field and nothing stored
    dup = app_client.post("/machines", owner["token"], body={
        "fleet_ref": "EX-05-001", "machine_class": "bobcat", "size_tonnes": 2, "hour_meter": 10, "home_yard": "Yard"})
    assert dup.status_code == 422 and dup.json().get("field") == "fleet_ref"
    # other non-excavator classes accepted; fixed set and size rules enforced
    bob = make_machine(app_client, owner["token"], "BOB-01", "bobcat", 2.5, 50, "Yard")
    sweep = make_machine(app_client, owner["token"], "SW-01", "road_sweeper", 12, 300, "Yard")
    bad_size = app_client.post("/machines", owner["token"], body={
        "fleet_ref": "EX-99", "machine_class": "excavator", "size_tonnes": 7, "hour_meter": 1, "home_yard": "Yard"})
    assert bad_size.status_code == 422 and bad_size.json().get("field") == "size_tonnes"
    assert app_client.get("/machines", owner["token"]).json()["count"] == 3

    # list filters by class and status; query values outside fixed sets refused 422
    only_bob = app_client.get("/machines?machine_class=bobcat", owner["token"]).json()
    assert only_bob["count"] == 1 and only_bob["machines"][0]["fleet_ref"] == "BOB-01"
    avail = app_client.get("/machines?status=available", owner["token"]).json()
    assert avail["count"] == 3

    # read one, patch, duplicate patch refused by field
    read = app_client.get(f"/machines/{ex['id']}", owner["token"])
    assert read.status_code == 200 and read.json()["fleet_ref"] == "EX-05-001"
    patched = app_client.patch(f"/machines/{ex['id']}", owner["token"], body={"hour_meter": 1210.0, "home_yard": "Sydney Yard"})
    assert patched.status_code == 200 and patched.json()["hour_meter"] == 1210.0
    dup_patch = app_client.patch(f"/machines/{ex['id']}", owner["token"], body={"fleet_ref": "BOB-01"})
    assert dup_patch.status_code == 422 and dup_patch.json().get("field") == "fleet_ref"
    bad_patch = app_client.patch(f"/machines/{ex['id']}", owner["token"], body={"machine_class": "spaceship"})
    assert bad_patch.status_code == 422 and bad_patch.json().get("field") == "machine_class"

    # retire: a retired machine cannot be booked out, patched or retired twice
    retired = app_client.post(f"/machines/{ex['id']}/retire", owner["token"], body={"reason": "Sold to another fleet"})
    assert retired.status_code == 200 and retired.json()["status"] == "retired"
    assert app_client.post(f"/machines/{ex['id']}/retire", owner["token"], body={"reason": "Again"}).status_code == 409
    assert app_client.patch(f"/machines/{ex['id']}", owner["token"], body={"home_yard": "Elsewhere"}).status_code == 409
    # renter cannot create, change, retire or remove machines
    r = app_client.post("/renters", owner["token"], body={
        "email": "renter.reg@example.com", "password": "RenterPass!23", "name": "R", "company_name": "C",
        "phone": "1", "address": "A"})
    renter_id = r.json()["id"]
    renter_token = app_client.post("/auth/login", body={"email": "renter.reg@example.com", "password": "RenterPass!23"}).json()["access_token"]
    assert app_client.post("/machines", renter_token, body={
        "fleet_ref": "HACK-1", "machine_class": "bobcat", "size_tonnes": 1, "hour_meter": 1, "home_yard": "Y"}).status_code == 403
    assert app_client.patch(f"/machines/{bob['id']}", renter_token, body={"home_yard": "X"}).status_code == 403
    assert app_client.post(f"/machines/{bob['id']}/retire", renter_token, body={"reason": "x"}).status_code == 403
    assert app_client.delete(f"/machines/{bob['id']}", renter_token).status_code == 403

    # delete is a soft removal: hidden from the active register, history stays
    removed = app_client.delete(f"/machines/{sweep['id']}", owner["token"])
    assert removed.status_code == 200 and removed.json()["deleted"] is True
    assert app_client.get(f"/machines/{sweep['id']}", owner["token"]).status_code == 404
    assert app_client.get("/machines", owner["token"]).json()["count"] == 2
    history = app_client.get(f"/machines/{ex['id']}/history", owner["token"])
    assert history.status_code == 200 and history.json()["count"] >= 3
    actions = [entry.get("action") for entry in history.json()["history"]]
    assert "created" in actions and "retired" in actions


def test_machine_corrections_with_reason_history_and_duplicate_ref(app_client, owner):
    m = make_machine(app_client, owner["token"], "EX-08-001", "excavator", 8, 900.0)
    other = make_machine(app_client, owner["token"], "EX-10-001", "excavator", 10, 800.0)

    corrected = app_client.post(f"/machines/{m['id']}/corrections", owner["token"], body={
        "field_name": "hour_meter", "new_value": "1220", "reason": "Meter reading corrected"})
    assert corrected.status_code == 200, corrected.text
    body = corrected.json()
    assert body["field_name"] == "hour_meter"
    assert float(body["old_value"]) == 900.0 and float(body["new_value"]) == 1220.0
    assert body["reason"] == "Meter reading corrected" and body["corrected_by"] == owner["user_id"] and body["version"] >= 1
    assert app_client.get(f"/machines/{m['id']}", owner["token"]).json()["hour_meter"] == 1220.0

    # the same value re-entered is not a correction
    same = app_client.post(f"/machines/{m['id']}/corrections", owner["token"], body={
        "field_name": "hour_meter", "new_value": "1220", "reason": "No change"})
    assert same.status_code == 422 and same.json().get("field") == "new_value"
    # duplicate fleet_ref refused; bad field refused 422 naming field_name
    dup = app_client.post(f"/machines/{m['id']}/corrections", owner["token"], body={
        "field_name": "fleet_ref", "new_value": "EX-10-001", "reason": "Duplicate"})
    assert dup.status_code == 422 and "fleet_ref" in dup.text
    bad_field = app_client.post(f"/machines/{m['id']}/corrections", owner["token"], body={
        "field_name": "status", "new_value": "available", "reason": "x"})
    assert bad_field.status_code == 422 and bad_field.json().get("field") == "field_name"
    # reason required
    no_reason = app_client.post(f"/machines/{m['id']}/corrections", owner["token"], body={
        "field_name": "home_yard", "new_value": "South Yard"})
    assert no_reason.status_code == 422 and no_reason.json().get("field") == "reason"

    # old value and history are kept
    hist = app_client.get(f"/machines/{m['id']}/history", owner["token"]).json()["history"]
    assert any(e.get("action") == "corrected" and e.get("old_value") == {"hour_meter": "900.000"} and e.get("reason") == "Meter reading corrected" for e in hist)
    assert any(e.get("action") == "created" for e in hist)


def test_locations_workshop_blocks_booking_and_renter_scoping(app_client, owner, add_renter):
    renter_a = add_renter("loc.a@example.com", name="Alice", company_name="Alice Hire")
    renter_b = add_renter("loc.b@example.com", name="Bob", company_name="Bob Plant")
    machine = make_machine(app_client, owner["token"], "EX-05-010", "excavator", 5, 1200.5, "Sydney Yard")
    make_rate(app_client, owner["token"], "excavator")
    contract = propose_contract(app_client, owner["token"], renter_a["id"], machine["id"], "C-LOC-001")
    # before acceptance a renter cannot see location: 404
    assert app_client.get(f"/machines/{machine['id']}/location", renter_a["token"]).status_code == 404
    assert app_client.get(f"/machines/{machine['id']}/locations", renter_a["token"]).status_code == 404
    assert app_client.get(f"/machines/{machine['id']}/location", renter_b["token"]).status_code == 404

    # renter A accepts (contacts open, contract active)
    acc = app_client.post(f"/contracts/{contract['id']}/accept", renter_a["token"], body={"seen_version": 1})
    assert acc.status_code == 200, acc.text

    # owner records site location
    loc = app_client.post(f"/machines/{machine['id']}/locations", owner["token"], body={
        "location_type": "site", "site_name": "North Shore Project", "note": "Delivered to site"})
    assert loc.status_code == 200 and loc.json()["set_by"] == owner["user_id"]
    loc_id = loc.json()["id"]
    assert app_client.get(f"/machines/{machine['id']}/location", owner["token"]).json()["location_type"] == "site"
    assert app_client.get(f"/machines/{machine['id']}/location", renter_a["token"]).json()["site_name"] == "North Shore Project"
    assert app_client.get(f"/machines/{machine['id']}/location", renter_b["token"]).status_code == 404
    assert app_client.get(f"/machines/{machine['id']}/locations", renter_a["token"]).json()["count"] == 1
    assert app_client.get(f"/machines/{machine['id']}/locations", renter_b["token"]).status_code == 404

    # correction on the latest location updates the current location; same value refused
    corr = app_client.post(f"/locations/{loc_id}/corrections", owner["token"], body={
        "field_name": "site_name", "new_value": "South Shore Project", "reason": "Wrong site entered"})
    assert corr.status_code == 200, corr.text
    assert corr.json()["old_value"] == "North Shore Project" and corr.json()["new_value"] == "South Shore Project"
    assert app_client.get(f"/machines/{machine['id']}/location", owner["token"]).json()["site_name"] == "South Shore Project"
    same = app_client.post(f"/locations/{loc_id}/corrections", owner["token"], body={
        "field_name": "site_name", "new_value": "South Shore Project", "reason": "Same"})
    assert same.status_code == 422

    # a workshop move puts the machine in maintenance and blocks booking
    workshop = app_client.post(f"/machines/{machine['id']}/locations", owner["token"], body={
        "location_type": "workshop", "site_name": "Sydney Workshop"})
    assert workshop.status_code == 200
    assert app_client.get(f"/machines/{machine['id']}", owner["token"]).json()["status"] == "in_maintenance"
    blocked = app_client.post("/bookings", owner["token"], body={
        "machine_id": machine["id"], "renter_id": renter_a["id"], "site_name": "North Shore Project",
        "expected_return_at": "2024-02-01T16:00:00+11:00"})
    assert blocked.status_code == 409 and "maintenance" in blocked.text.lower()
    assert app_client.get("/bookings", owner["token"]).json()["count"] == 0

    # history includes all entries; owner sees all, renter only their machines
    hist = app_client.get(f"/machines/{machine['id']}/locations", owner["token"]).json()
    assert hist["count"] == 2
    # returning to yard makes the machine available again
    yard = app_client.post(f"/machines/{machine['id']}/locations", owner["token"], body={
        "location_type": "yard", "site_name": "Sydney Yard"})
    assert yard.status_code == 200
    assert app_client.get(f"/machines/{machine['id']}", owner["token"]).json()["status"] == "available"
    # out-of-set location type refused naming the field
    bad = app_client.post(f"/machines/{machine['id']}/locations", owner["token"], body={
        "location_type": "moon", "site_name": "X"})
    assert bad.status_code == 422 and bad.json().get("field") == "location_type"


def test_current_location_answers_home_yard_before_any_entry_and_stays_scoped(app_client, owner, add_renter):
    """The plan's sample request for GET /machines/{id}/location (a machine just created) answers its home yard."""
    renter_a = add_renter("loc.a@example.com", name="Loc A", company_name="Loc A Hire")
    renter_b = add_renter("loc.b@example.com", name="Loc B", company_name="Loc B Hire")
    machine = make_machine(app_client, owner["token"], "EX-05-200", "excavator", 5, 1200.5, home_yard="Sydney Yard")

    # no location row has been written yet, yet the owner's current location is the machine's home yard
    now = app_client.get(f"/machines/{machine['id']}/location", owner["token"])
    assert now.status_code == 200, now.text
    body = now.json()
    assert body["machine_id"] == machine["id"] and body["location_type"] == "yard"
    assert body["site_name"] == "Sydney Yard" and body["set_by"] and body["recorded_at"]
    # history is still empty until an entry is written; the default is not a stored row
    assert app_client.get(f"/machines/{machine['id']}/locations", owner["token"]).json()["count"] == 0

    # a renter on their own open contract sees it too; another renter and a proposed-only renter get 404
    machine_b = make_machine(app_client, owner["token"], "EX-05-201", "excavator", 5, 100, home_yard="Parramatta Yard")
    make_rate(app_client, owner["token"], "excavator")
    contract = propose_contract(app_client, owner["token"], renter_a["id"], machine["id"], "C-LOC-200")
    proposed_view = app_client.get(f"/machines/{machine['id']}/location", renter_a["token"])
    assert proposed_view.status_code == 404
    assert app_client.post(f"/contracts/{contract['id']}/accept", renter_a["token"], body={"seen_version": 1}).status_code == 200
    mine = app_client.get(f"/machines/{machine['id']}/location", renter_a["token"])
    assert mine.status_code == 200 and mine.json()["site_name"] == "Sydney Yard"
    assert app_client.get(f"/machines/{machine['id']}/location", renter_b["token"]).status_code == 404
    assert app_client.get(f"/machines/{machine_b['id']}/location", renter_a["token"]).status_code == 404
    assert app_client.get(f"/machines/{machine['id']}/location", renter_a["token"]).json()["location_type"] == "yard"

    # once a site entry exists the current location is that entry
    site = app_client.post(f"/machines/{machine['id']}/locations", owner["token"], body={
        "location_type": "site", "site_name": "North Shore Project"})
    assert site.status_code == 200
    assert app_client.get(f"/machines/{machine['id']}/location", owner["token"]).json()["site_name"] == "North Shore Project"
