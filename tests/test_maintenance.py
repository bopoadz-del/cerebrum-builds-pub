"""Maintenance schedules, due/overdue across the deploy time zone, services and corrections."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from conftest import make_machine, make_rate, propose_contract


def test_schedule_create_change_end_due_overdue_and_service_restart(app_client, owner, renter):
    machine = make_machine(app_client, owner["token"], "EX-05-020", "excavator", 5, 1200.5)
    # missing interval and mismatched class refused
    no_interval = app_client.post("/maintenance-schedules", owner["token"], body={
        "machine_id": machine["id"], "last_service_date": "2024-01-15", "last_service_hour_meter": 1000})
    assert no_interval.status_code == 422 and no_interval.json().get("field") in ("interval_hours", "interval_days")
    wrong_class = app_client.post("/maintenance-schedules", owner["token"], body={
        "machine_id": machine["id"], "machine_class": "bobcat", "interval_days": 30,
        "last_service_date": "2024-01-15", "last_service_hour_meter": 1000})
    assert wrong_class.status_code == 422 and wrong_class.json().get("field") == "machine_class"

    created = app_client.post("/maintenance-schedules", owner["token"], body={
        "machine_id": machine["id"], "machine_class": "excavator", "interval_hours": 250, "interval_days": 30,
        "last_service_date": "2024-01-15", "last_service_hour_meter": 1000})
    assert created.status_code == 200, created.text
    sched = created.json()
    assert sched["machine_id"] == machine["id"] and sched["interval_hours"] == 250.0 and sched["interval_days"] == 30
    sid = sched["id"]

    # due on the exact due date (2024-02-14), not before, overdue after
    before = app_client.get("/maintenance/due?as_of_date=2024-02-13", owner["token"]).json()
    assert before["count"] == 0
    on_day = app_client.get("/maintenance/due?as_of_date=2024-02-14", owner["token"]).json()
    assert on_day["count"] == 1 and on_day["items"][0]["status"] == "due"
    item = on_day["items"][0]
    assert item["next_due_date"] == "2024-02-14" and item["next_due_hour_meter"] == 1250.0
    assert item["remaining_days"] == 0 and item["remaining_hours"] == 49.5
    after = app_client.get("/maintenance/due?as_of_date=2024-02-15", owner["token"]).json()
    assert after["count"] == 1 and after["items"][0]["status"] == "overdue"
    # optional as_of_date defaults to today where the users are; the schedule is long overdue now
    default_due = app_client.get("/maintenance/due", owner["token"]).json()
    assert default_due["count"] == 1 and default_due["items"][0]["status"] == "overdue"

    # schedules list carries due state computed on read
    listed = app_client.get("/maintenance-schedules", owner["token"]).json()
    assert listed["count"] == 1 and listed["schedules"][0]["status"] == "overdue"
    assert app_client.get("/maintenance-schedules", renter["token"]).status_code == 403

    # a service refused without its date or meter reading; nothing stored
    no_meter = app_client.post("/maintenance-services", owner["token"], body={
        "machine_id": machine["id"], "schedule_id": sid, "service_date": "2024-03-01"})
    assert no_meter.status_code == 422 and no_meter.json().get("field") == "meter_reading"
    no_date = app_client.post("/maintenance-services", owner["token"], body={
        "machine_id": machine["id"], "schedule_id": sid, "meter_reading": 1300.5})
    assert no_date.status_code == 422 and no_date.json().get("field") == "service_date"
    wrong_sched = app_client.post("/maintenance-services", owner["token"], body={
        "machine_id": machine["id"], "schedule_id": 99999, "service_date": "2024-03-01", "meter_reading": 1300.5})
    assert wrong_sched.status_code == 404

    # recording the service restarts the schedule and updates the machine's meter
    svc = app_client.post("/maintenance-services", owner["token"], body={
        "machine_id": machine["id"], "schedule_id": sid, "service_date": "2024-03-01",
        "meter_reading": 1300.5, "note": "250h service"})
    assert svc.status_code == 200, svc.text
    svc_body = svc.json()
    assert svc_body["next_due_date"] == "2024-03-31" and svc_body["next_due_hour_meter"] == 1550.5
    assert app_client.get(f"/machines/{machine['id']}", owner["token"]).json()["hour_meter"] == 1300.5
    in_catalogue = app_client.get("/maintenance-schedules", owner["token"]).json()["schedules"][0]
    assert in_catalogue["last_service_date"] == "2024-03-01" and in_catalogue["last_service_hour_meter"] == 1300.5
    assert in_catalogue["services"][0]["service_date"] == "2024-03-01"
    assert app_client.get("/maintenance/due?as_of_date=2024-03-30", owner["token"]).json()["count"] == 0
    assert app_client.get("/maintenance/due?as_of_date=2024-03-31", owner["token"]).json()["items"][0]["status"] == "due"

    # correction of the recorded service: reason required, same value refused, schedule recalculated
    svc_id = svc_body["id"]
    corr = app_client.post(f"/maintenance-services/{svc_id}/corrections", owner["token"], body={
        "field_name": "meter_reading", "new_value": "1310.5", "reason": "Meter reading corrected"})
    assert corr.status_code == 200, corr.text
    cbody = corr.json()
    assert cbody["next_due_hour_meter"] == 1560.5 and cbody["version"] >= 1
    assert cbody["old_value"] == "1300.500" and cbody["new_value"] == "1310.500"
    same = app_client.post(f"/maintenance-services/{svc_id}/corrections", owner["token"], body={
        "field_name": "meter_reading", "new_value": "1310.5", "reason": "Same"})
    assert same.status_code == 422 and same.json().get("field") == "new_value"
    assert app_client.get(f"/machines/{machine['id']}", owner["token"]).json()["hour_meter"] == 1310.5

    # change schedule
    patched = app_client.patch(f"/maintenance-schedules/{sid}", owner["token"], body={"interval_days": 45, "interval_hours": 300})
    assert patched.status_code == 200 and patched.json()["interval_days"] == 45 and patched.json()["interval_hours"] == 300.0
    bad_patch = app_client.patch(f"/maintenance-schedules/{sid}", owner["token"], body={"interval_days": 0})
    assert bad_patch.status_code == 422 and bad_patch.json().get("field") == "interval_days"

    # end schedule: history stays, due list excludes it, a second end is a conflict, services refused
    ended = app_client.delete(f"/maintenance-schedules/{sid}", owner["token"])
    assert ended.status_code == 200 and ended.json()["ended"] is True
    assert app_client.delete(f"/maintenance-schedules/{sid}", owner["token"]).status_code == 409
    assert app_client.get("/maintenance-schedules", owner["token"]).json()["count"] == 0
    assert app_client.get("/maintenance/due?as_of_date=2024-03-31", owner["token"]).json()["count"] == 0
    after_end = app_client.post("/maintenance-services", owner["token"], body={
        "machine_id": machine["id"], "schedule_id": sid, "service_date": "2024-04-01", "meter_reading": 1400})
    assert after_end.status_code == 409
    hist = app_client.get(f"/maintenance-services/{svc_id}/corrections", owner["token"]).status_code  # route is POST only
    assert hist in (401, 405)


def test_due_and_overdue_read_the_users_day_in_fleet101_timezone(app_client, owner, monkeypatch):
    # Set the deploy timezone to Honolulu (UTC-10). Its calendar day can differ from the server's UTC day.
    monkeypatch.setenv("FLEET101_TIMEZONE", "Pacific/Honolulu")
    tz = ZoneInfo("Pacific/Honolulu")
    user_today = datetime.now(tz).date()
    yesterday = user_today - timedelta(days=1)
    machine = make_machine(app_client, owner["token"], "EX-03-030", "excavator", 3, 500.0)
    created = app_client.post("/maintenance-schedules", owner["token"], body={
        "machine_id": machine["id"], "interval_days": 1,
        "last_service_date": yesterday.isoformat(), "last_service_hour_meter": 400})
    assert created.status_code == 200, created.text
    # next due date is the user's today -> due (not overdue) when as_of_date defaults to the user's today
    due = app_client.get("/maintenance/due", owner["token"]).json()
    assert due["count"] == 1
    item = due["items"][0]
    assert item["next_due_date"] == user_today.isoformat()
    assert item["status"] == "due" and item["remaining_days"] == 0


def test_workshop_machine_cannot_be_booked(app_client, owner, renter):
    machine = make_machine(app_client, owner["token"], "EX-08-040", "excavator", 8, 800)
    loc = app_client.post(f"/machines/{machine['id']}/locations", owner["token"], body={
        "location_type": "workshop", "site_name": "Main Workshop"})
    assert loc.status_code == 200
    refused = app_client.post("/bookings", owner["token"], body={
        "machine_id": machine["id"], "renter_id": renter["id"], "site_name": "Site Z",
        "expected_return_at": "2024-02-01T16:00:00+11:00"})
    assert refused.status_code == 409 and "maintenance" in refused.text.lower()
    assert app_client.get("/bookings", owner["token"]).json()["count"] == 0
