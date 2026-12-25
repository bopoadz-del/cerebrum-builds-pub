import warnings

import pytest
from fastapi.testclient import TestClient

warnings.filterwarnings("ignore")
SECRET = "T3st-S3cret-Key-0123456789-abcdefghijklmnop"


def configure(monkeypatch, data_dir, **extra):
    values = {
        "DATA_DIR": str(data_dir), "DATABASE_URL": "", "AUTH_SECRET": SECRET,
        "FIRST_ADMIN_EMAIL": "admin@example.ae", "FIRST_ADMIN_PASSWORD": "StrongPass123!",
        "FIRST_ADMIN_NAME": "Office Admin", "OFFICE_ALERT_EMAIL": "admin@example.ae",
        "PLATFORM_COUNTRY": "AE", "PLATFORM_CURRENCY": "AED", "PLATFORM_TAX_RATE": "0.05",
        "PLATFORM_TIME_ZONE": "Asia/Dubai", "STOCK_COVER_LOW_DAYS": "30",
        "STOCK_COUNT_DIFF_PERCENT": "10", "WORK_ORDER_SILENCE_DAYS": "3",
        "WORKER_INTERVAL_SECONDS": "3600", "EMAIL_PROVIDER": "", "SMTP_HOST": "",
        "SMTP_PORT": "", "SMTP_USER": "", "SMTP_PASS": "", "SMTP_URL": "",
        "SENDGRID_API_KEY": "", "AWS_REGION": "", "DEFAULT_FROM_EMAIL": "",
    }
    values.update(extra)
    for k, v in values.items():
        monkeypatch.setenv(k, v)


@pytest.fixture
def client(tmp_path, monkeypatch):
    configure(monkeypatch, tmp_path / "data")
    from app.adapters import database_adapter as db
    db.reset_caches()
    from app.main import app
    with TestClient(app) as c:
        yield c
    db.reset_caches()


def admin(client):
    r = client.post("/users", json={
        "email": "admin@example.ae", "password": "StrongPass123!",
        "name": "Office Admin", "role": "office_manager", "idempotency_key": "boot-1",
    })
    assert r.status_code == 200, r.text
    login = client.post("/auth/login", json={"email": "admin@example.ae", "password": "StrongPass123!"})
    assert login.status_code == 200, login.text
    return {"Authorization": "Bearer " + login.json()["access_token"]}


def setup_base(client, headers):
    owner = client.post("/owners", headers=headers, json={
        "name": "Al Noor Properties", "contact_email": "owner@alnoor.ae", "idempotency_key": "owner-1",
    }).json()
    building = client.post("/buildings", headers=headers, json={
        "owner_id": owner["id"], "name": "Al Noor Tower", "code": "BLD-01",
        "address": "Sheikh Zayed Road, Dubai", "idempotency_key": "bldg-1",
    }).json()
    tech1 = client.post("/admin/users", headers=headers, json={
        "email": "tech@example.ae", "password": "TechPass123!", "name": "Field Tech",
        "role": "technician", "idempotency_key": "tech-1",
    }).json()
    tech2 = client.post("/admin/users", headers=headers, json={
        "email": "tech2@example.ae", "password": "TechPass456!", "name": "Second Tech",
        "role": "technician", "idempotency_key": "tech-2",
    }).json()
    return owner, building, tech1, tech2


def create_wo(client, headers, building_id, number="WO-1001"):
    r = client.post("/work-orders", headers=headers, json={
        "building_id": building_id, "work_order_no": number, "title": "AC not cooling",
        "description": "Chiller alarm in lobby", "priority": "high",
        "reported_on": "2025-01-10", "idempotency_key": "key-" + number,
    })
    assert r.status_code == 200, r.text
    return r.json()


def test_work_order_lifecycle_completion_rules_and_closed_refusals(client):
    headers = admin(client)
    owner, building, tech1, tech2 = setup_base(client, headers)
    wo = create_wo(client, headers, building["id"])

    # A completion without a photo is refused at the field.
    missing_photo = client.post(f"/work-orders/{wo['id']}/complete", headers=headers,
        data={"completion_note": "Done"})
    assert missing_photo.status_code == 422 and missing_photo.json().get("field") == "file"

    assigned = client.post(f"/work-orders/{wo['id']}/assign-technician", headers=headers,
        json={"user_id": tech1["id"], "note": "Please attend"})
    assert assigned.status_code == 200, assigned.text
    assert assigned.json()["status"] == "assigned" and assigned.json()["assigned_user_id"] == tech1["id"]

    # Cannot close from assigned, and cannot close without the completion note + photo.
    bad = client.post(f"/work-orders/{wo['id']}/transition", headers=headers, json={"event": "close"})
    assert bad.status_code == 409 and bad.json().get("status") == "assigned"

    started = client.post(f"/work-orders/{wo['id']}/transition", headers=headers, json={"event": "start"})
    assert started.status_code == 200 and started.json()["status"] == "in_progress"

    completed = client.post(f"/work-orders/{wo['id']}/complete", headers=headers,
        files={"file": ("completion.jpg", b"JPEG completion bytes", "image/jpeg")},
        data={"completion_note": "Replaced faulty thermostat and tested cooling", "note": "Completed on site"})
    assert completed.status_code == 200, completed.text
    assert completed.json()["status"] == "completed" and completed.json()["file_id"]

    # Second completion press moves nothing and tells the current state.
    again = client.post(f"/work-orders/{wo['id']}/complete", headers=headers,
        files={"file": ("completion2.jpg", b"JPEG completion 2", "image/jpeg")},
        data={"completion_note": "Again"})
    assert again.status_code == 409 and again.json().get("status") == "completed"

    closed = client.post(f"/work-orders/{wo['id']}/transition", headers=headers, json={"event": "close"})
    assert closed.status_code == 200 and closed.json()["status"] == "closed"
    # Closed order takes no new work or files and a repeated close tells the current state.
    photo = client.post(f"/work-orders/{wo['id']}/photos", headers=headers,
        files={"file": ("late.jpg", b"JPEG late", "image/jpeg")}, data={"kind": "other"})
    assert photo.status_code == 409
    twice = client.post(f"/work-orders/{wo['id']}/transition", headers=headers, json={"event": "close"})
    assert twice.status_code == 409 and twice.json().get("status") == "closed"

    # Correction after closure is accepted, keeps the old version and records history.
    first_title = client.post(f"/work-orders/{wo['id']}/corrections", headers=headers, json={
        "field_name": "title", "new_value": "AC unit not cooling in lobby", "reason": "Correct fault description",
    })
    assert first_title.status_code == 200, first_title.text
    assert first_title.json()["status"] == "closed" and first_title.json()["old_value"] == "AC not cooling"
    reassign = client.post(f"/work-orders/{wo['id']}/corrections", headers=headers, json={
        "field_name": "assigned_user_id", "new_value": tech2["id"], "reason": "Correct assignee",
    })
    assert reassign.status_code == 200, reassign.text
    detail = client.get(f"/work-orders/{wo['id']}", headers=headers).json()
    assert detail["title"] == "AC unit not cooling in lobby"
    assert detail["assigned_user_id"] == tech2["id"]
    assert any(f["kind"] == "completion" for f in detail["files"])
    assert any(h["action"] == "correction" for h in detail["history"])
    audit = client.get("/audit?resource_type=work_order&limit=100", headers=headers).json()
    assert any(e["action"] == "work_order.correction" for e in audit["events"])
    old_values = [e["details"].get("before", {}).get("title") for e in audit["events"] if e["action"] == "work_order.correction"]
    assert "AC not cooling" in old_values


def test_silence_days_exit_and_stock_bounds_and_cancel_unwind(client, monkeypatch):
    headers = admin(client)
    owner, building, tech1, tech2 = setup_base(client, headers)
    wo = create_wo(client, headers, building["id"], "WO-3001")
    client.post(f"/work-orders/{wo['id']}/assign-technician", headers=headers, json={"user_id": tech1["id"]})
    too_soon = client.post(f"/work-orders/{wo['id']}/transition", headers=headers, json={"event": "no_answer"})
    assert too_soon.status_code == 409
    monkeypatch.setenv("WORK_ORDER_SILENCE_DAYS", "0")
    ended = client.post(f"/work-orders/{wo['id']}/transition", headers=headers, json={"event": "no_answer"})
    assert ended.status_code == 200 and ended.json()["status"] == "cancelled"

    wo2 = create_wo(client, headers, building["id"], "WO-3002")
    part = client.post("/parts", headers=headers, json={
        "code": "FILTER-01", "name": "AC Filter", "unit": "pcs", "idempotency_key": "part-1",
    }).json()
    store = client.post("/stores", headers=headers, json={
        "name": "Main Store", "code": "STORE-1", "idempotency_key": "store-1",
    }).json()
    level = client.post("/stock/levels", headers=headers, json={
        "part_id": part["id"], "store_id": store["id"], "on_hand": 5, "reorder_point": 2,
        "safety_stock": 1, "last_count": 5, "current_count": 5, "idempotency_key": "level-1",
    })
    assert level.status_code == 200, level.text
    issued = client.post("/stock/issues", headers=headers, json={
        "part_id": part["id"], "store_id": store["id"], "work_order_id": wo2["id"],
        "quantity": 3, "reason": "Used on repair", "idempotency_key": "issue-1",
    })
    assert issued.status_code == 200 and issued.json()["on_hand"] == 2
    # Same idempotency key counts once.
    issued_again = client.post("/stock/issues", headers=headers, json={
        "part_id": part["id"], "store_id": store["id"], "work_order_id": wo2["id"],
        "quantity": 3, "reason": "Used on repair", "idempotency_key": "issue-1",
    })
    assert issued_again.status_code == 200 and issued_again.json()["movement_id"] == issued.json()["movement_id"]
    too_many = client.post("/stock/returns", headers=headers, json={
        "part_id": part["id"], "store_id": store["id"], "work_order_id": wo2["id"],
        "quantity": 4, "reason": "Unused", "idempotency_key": "return-bad",
    })
    assert too_many.status_code == 422 and too_many.json().get("field") == "quantity"
    returned = client.post("/stock/returns", headers=headers, json={
        "part_id": part["id"], "store_id": store["id"], "work_order_id": wo2["id"],
        "quantity": 1, "reason": "Unused", "idempotency_key": "return-1",
    })
    assert returned.status_code == 200 and returned.json()["on_hand"] == 3
    # Cancelling unwinds the outstanding issued stock (3 issued - 1 returned = 2).
    cancelled = client.post(f"/work-orders/{wo2['id']}/transition", headers=headers,
        json={"event": "cancel", "note": "Duplicate request", "reason": "Duplicate"})
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
    pos = client.get("/stock/position", headers=headers).json()
    row = [r for r in pos["rows"] if r["part_id"] == part["id"] and r["store_id"] == store["id"]][0]
    assert row["on_hand"] == 5
    # Cancelled order takes no new stock.
    blocked = client.post("/stock/issues", headers=headers, json={
        "part_id": part["id"], "store_id": store["id"], "work_order_id": wo2["id"],
        "quantity": 1, "idempotency_key": "issue-after-cancel",
    })
    assert blocked.status_code == 409


def test_building_and_cover_corrections_keep_history(client):
    headers = admin(client)
    owner, building, tech1, tech2 = setup_base(client, headers)
    other = client.post("/buildings", headers=headers, json={
        "owner_id": owner["id"], "name": "Second Tower", "code": "BLD-02",
        "address": "Dubai", "idempotency_key": "bldg-2",
    }).json()
    corrected = client.post(f"/buildings/{building['id']}/corrections", headers=headers, json={
        "field_name": "name", "new_value": "Al Noor Tower B", "reason": "Correct building name",
    })
    assert corrected.status_code == 200, corrected.text
    assert corrected.json()["old_value"] == "Al Noor Tower" and corrected.json()["new_value"] == "Al Noor Tower B"
    assert client.get(f"/buildings/{building['id']}", headers=headers).json()["name"] == "Al Noor Tower B"
    dup = client.post(f"/buildings/{building['id']}/corrections", headers=headers, json={
        "field_name": "code", "new_value": "BLD-02", "reason": "Duplicate code should be refused",
    })
    assert dup.status_code == 422 and dup.json().get("field") == "code"
    audit = client.get(f"/audit?resource_type=building&resource_id={building['id']}", headers=headers).json()
    assert any(e["action"] == "building.correction" and e["details"].get("before", {}).get("name") == "Al Noor Tower" for e in audit["events"])

    contractor = client.post("/contractors", headers=headers, json={
        "name": "CoolFix Contracting LLC", "contact_email": "ops@coolfix.ae",
        "trade_licence_no": "DED-112233", "idempotency_key": "contractor-1",
    }).json()
    cover = client.post(f"/contractors/{contractor['id']}/covers", headers=headers,
        files={"file": ("policy.pdf", b"PDF sample policy", "application/pdf")},
        data={"kind": "Public Liability Insurance", "issuer": "Orient Insurance",
              "number": "POL-2025-001", "insured": "CoolFix Contracting LLC", "sum": "1000000",
              "currency": "AED", "valid_from": "2025-01-01", "valid_to": "2027-12-31",
              "idempotency_key": "cover-1"}).json()
    fixed = client.post(f"/contractors/{contractor['id']}/covers/{cover['cover_id']}/corrections",
        headers=headers, data={"field_name": "number", "new_value": "POL-2025-001A",
                               "reason": "Correct policy number"})
    assert fixed.status_code == 200, fixed.text
    assert fixed.json()["old_value"] == "POL-2025-001" and fixed.json()["new_value"] == "POL-2025-001A"
    listed = client.get(f"/contractors/{contractor['id']}/covers", headers=headers).json()
    assert listed["covers"][0]["number"] == "POL-2025-001A"
    audit = client.get(f"/audit?resource_type=contractor_cover&resource_id={cover['cover_id']}", headers=headers).json()
    assert any(e["action"] == "contractor_cover.correction" for e in audit["events"])


def test_self_approval_guard_and_work_order_building_correction(client):
    headers = admin(client)
    owner, building, tech1, tech2 = setup_base(client, headers)
    # A second owner with its own building: correcting the work order's building carries that owner.
    owner2 = client.post("/owners", headers=headers, json={
        "name": "Second Owner LLC", "contact_email": "owner2@example.ae", "idempotency_key": "owner-2",
    }).json()
    building2 = client.post("/buildings", headers=headers, json={
        "owner_id": owner2["id"], "name": "Second Building", "code": "BLD-02",
        "address": "Dubai Marina", "idempotency_key": "bldg-2",
    }).json()
    wo = create_wo(client, headers, building["id"], "WO-7001")
    client.post(f"/work-orders/{wo['id']}/assign-technician", headers=headers, json={"user_id": tech1["id"]})
    moved = client.post(f"/work-orders/{wo['id']}/corrections", headers=headers, json={
        "field_name": "building_id", "new_value": building2["id"], "reason": "Wrong building entered",
    })
    assert moved.status_code == 200, moved.text
    detail = client.get(f"/work-orders/{wo['id']}", headers=headers).json()
    assert detail["building_id"] == building2["id"] and detail["owner_id"] == owner2["id"]

    completed = client.post(f"/work-orders/{wo['id']}/complete", headers=headers,
        files={"file": ("completion.jpg", b"JPEG completion bytes", "image/jpeg")},
        data={"completion_note": "Done on site"})
    assert completed.status_code == 200, completed.text
    # With only one office_manager the same person may verify and close; the audit records it.
    verified = client.post(f"/work-orders/{wo['id']}/transition", headers=headers, json={"event": "verify"})
    assert verified.status_code == 200, verified.text
    assert "one and the same person" in verified.json()["message"]
    audit = client.get(f"/audit?resource_type=work_order&resource_id={wo['id']}", headers=headers).json()
    verify_events = [e for e in audit["events"] if e["action"] == "work_order.verify"]
    assert verify_events and verify_events[-1]["details"]["after"]["approval"]["same_person"] is True

    # A second office_manager exists: the person who completed the order may not close it.
    client.post("/admin/users", headers=headers, json={
        "email": "second.manager@example.ae", "password": "SecondPass123!",
        "name": "Second Manager", "role": "office_manager", "idempotency_key": "mgr-2",
    })
    mgr_login = client.post("/auth/login", json={"email": "second.manager@example.ae", "password": "SecondPass123!"})
    mgr_headers = {"Authorization": "Bearer " + mgr_login.json()["access_token"]}
    self_close = client.post(f"/work-orders/{wo['id']}/transition", headers=headers, json={"event": "close"})
    assert self_close.status_code == 409 and self_close.json().get("field") == "approved_by"
    closed = client.post(f"/work-orders/{wo['id']}/transition", headers=mgr_headers, json={"event": "close"})
    assert closed.status_code == 200 and closed.json()["status"] == "closed"
    audit = client.get(f"/audit?resource_type=work_order&resource_id={wo['id']}", headers=headers).json()
    close_events = [e for e in audit["events"] if e["action"] == "work_order.close"]
    assert close_events and close_events[-1]["details"]["after"]["approval"]["same_person"] is False
