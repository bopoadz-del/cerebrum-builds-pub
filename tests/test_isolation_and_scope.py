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
    return {"Authorization": "Bearer " + login.json()["access_token"]}, login.json()


def login_as(client, email, password):
    r = client.post("/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["access_token"]}, r.json()


def build_fixture(client, headers):
    owner1 = client.post("/owners", headers=headers, json={
        "name": "Al Noor Properties", "contact_email": "owner@alnoor.ae", "phone": "+971501234567",
        "trn": "100123456789", "billing_address": "Dubai, UAE", "idempotency_key": "owner-1",
    }).json()
    owner2 = client.post("/owners", headers=headers, json={
        "name": "Other Owner LLC", "contact_email": "other@owner.ae", "idempotency_key": "owner-2",
    }).json()
    bld1 = client.post("/buildings", headers=headers, json={
        "owner_id": owner1["id"], "name": "Al Noor Tower", "code": "BLD-01",
        "address": "Sheikh Zayed Road, Dubai", "idempotency_key": "bldg-1",
    }).json()
    bld2 = client.post("/buildings", headers=headers, json={
        "owner_id": owner2["id"], "name": "Other Tower", "code": "BLD-02",
        "address": "Dubai", "idempotency_key": "bldg-2",
    }).json()
    contractor = client.post("/contractors", headers=headers, json={
        "name": "CoolFix Contracting LLC", "contact_email": "ops@coolfix.ae",
        "phone": "+971502223344", "trade_licence_no": "DED-112233", "idempotency_key": "contractor-1",
    }).json()
    owner1_user = client.post(f"/owners/{owner1['id']}/users", headers=headers, json={
        "email": "owner.user@alnoor.ae", "password": "OwnerPass123!", "name": "Owner User",
        "role": "owner", "idempotency_key": "owner-user-1",
    }).json()
    owner2_user = client.post(f"/owners/{owner2['id']}/users", headers=headers, json={
        "email": "owner.user@other.ae", "password": "OwnerPass123!", "name": "Other Owner User",
        "role": "owner", "idempotency_key": "owner-user-2",
    }).json()
    contractor_user = client.post(f"/contractors/{contractor['id']}/users", headers=headers, json={
        "email": "contractor.user@coolfix.ae", "password": "ContractorPass123!",
        "name": "Contractor User", "role": "contractor", "idempotency_key": "contractor-user-1",
    }).json()
    wo1 = client.post("/work-orders", headers=headers, json={
        "building_id": bld1["id"], "work_order_no": "WO-1001", "title": "AC not cooling",
        "description": "Chiller alarm", "priority": "high", "reported_on": "2025-01-10",
        "idempotency_key": "wo-1",
    }).json()
    wo2 = client.post("/work-orders", headers=headers, json={
        "building_id": bld2["id"], "work_order_no": "WO-2001", "title": "Lift fault",
        "description": "Lift stopped", "priority": "urgent", "reported_on": "2025-01-11",
        "idempotency_key": "wo-2",
    }).json()
    assert client.post(f"/work-orders/{wo1['id']}/assign-contractor", headers=headers, json={"contractor_id": contractor["id"]}).status_code == 200
    inv1 = client.post("/invoices", headers=headers, json={
        "owner_id": owner1["id"], "building_id": bld1["id"], "invoice_no": "INV-1001",
        "period_start": "2025-01-01", "period_end": "2025-01-31",
        "line_description": "January maintenance", "line_amount": 1000.0, "idempotency_key": "inv-1",
    }).json()
    inv2 = client.post("/invoices", headers=headers, json={
        "owner_id": owner2["id"], "building_id": bld2["id"], "invoice_no": "INV-2001",
        "period_start": "2025-01-01", "period_end": "2025-01-31",
        "line_description": "January maintenance", "line_amount": 500.0, "idempotency_key": "inv-2",
    }).json()
    cover = client.post(f"/contractors/{contractor['id']}/covers", headers=headers,
        files={"file": ("policy.pdf", b"PDF sample policy", "application/pdf")},
        data={"kind": "Public Liability Insurance", "issuer": "Orient Insurance",
              "number": "POL-2025-001", "insured": "CoolFix Contracting LLC", "sum": "1000000",
              "currency": "AED", "valid_from": "2025-01-01", "valid_to": "2027-12-31",
              "idempotency_key": "cover-1"}).json()
    return dict(owner1=owner1, owner2=owner2, bld1=bld1, bld2=bld2, contractor=contractor,
                owner1_user=owner1_user, owner2_user=owner2_user, contractor_user=contractor_user,
                wo1=wo1, wo2=wo2, inv1=inv1, inv2=inv2, cover=cover)


def test_second_tenant_is_created_and_every_cross_tenant_read_is_404(client):
    headers, _ = admin(client)
    data = build_fixture(client, headers)
    created = client.post("/tenants", headers=headers, json={
        "tenant_name": "Second Customer Maintenance", "owner_email": "second.admin@example.ae",
        "owner_password": "SecondPass123!", "owner_name": "Second Admin",
        "owner_role": "office_manager", "idempotency_key": "tenant-create-2",
    })
    assert created.status_code == 200, created.text
    headers2, login2 = login_as(client, "second.admin@example.ae", "SecondPass123!")
    assert login2["tenant_id"] == created.json()["tenant_id"]
    # Lists are empty for the other customer.
    assert client.get("/buildings", headers=headers2).json()["count"] == 0
    assert client.get("/work-orders", headers=headers2).json()["count"] == 0
    assert client.get("/invoices", headers=headers2).json()["count"] == 0
    assert client.get("/owners", headers=headers2).json()["count"] == 0
    # Every direct read answers 404 (never 403 and never the record).
    assert client.get(f"/buildings/{data['bld1']['id']}", headers=headers2).status_code == 404
    assert client.get(f"/work-orders/{data['wo1']['id']}", headers=headers2).status_code == 404
    assert client.get(f"/invoices/{data['inv1']['id']}", headers=headers2).status_code == 404
    assert client.get(f"/contractors/{data['contractor']['id']}/covers", headers=headers2).status_code == 404
    assert client.get(f"/files/{data['cover']['file_id']}", headers=headers2).status_code == 404
    # Notifications and audit do not show the other customer.
    assert client.get("/notifications", headers=headers2).json()["count"] == 0
    events = client.get("/audit", headers=headers2).json()["events"]
    assert all(e["tenant_id"] == login2["tenant_id"] for e in events)
    # The second customer can use the same code/number reference as the first.
    o = client.post("/owners", headers=headers2, json={
        "name": "Second Owner", "contact_email": "so@example.ae", "idempotency_key": "o2",
    }).json()
    b = client.post("/buildings", headers=headers2, json={
        "owner_id": o["id"], "name": "Second Building", "code": "BLD-01",
        "address": "Dubai", "idempotency_key": "b2",
    })
    assert b.status_code == 200, b.text


def test_owner_and_contractor_scope_and_field_redaction(client):
    headers, _ = admin(client)
    data = build_fixture(client, headers)
    headers_owner1, _ = login_as(client, "owner.user@alnoor.ae", "OwnerPass123!")
    headers_owner2, _ = login_as(client, "owner.user@other.ae", "OwnerPass123!")
    headers_contractor, _ = login_as(client, "contractor.user@coolfix.ae", "ContractorPass123!")

    # Owner 1 sees only its own company, building, work order and invoice.
    owners = client.get("/owners", headers=headers_owner1).json()["owners"]
    assert [o["id"] for o in owners] == [data["owner1"]["id"]]
    buildings = client.get("/buildings", headers=headers_owner1).json()["buildings"]
    assert [b["id"] for b in buildings] == [data["bld1"]["id"]]
    work_orders = client.get("/work-orders", headers=headers_owner1).json()["work_orders"]
    assert [w["id"] for w in work_orders] == [data["wo1"]["id"]]
    invoices = client.get("/invoices", headers=headers_owner1).json()["invoices"]
    assert [i["id"] for i in invoices] == [data["inv1"]["id"]]
    assert client.get(f"/buildings/{data['bld2']['id']}", headers=headers_owner1).status_code == 404
    assert client.get(f"/work-orders/{data['wo2']['id']}", headers=headers_owner1).status_code == 404
    assert client.get(f"/invoices/{data['inv2']['id']}", headers=headers_owner1).status_code == 404
    # Owner 2 sees its own records, not owner 1's.
    assert [b["id"] for b in client.get("/buildings", headers=headers_owner2).json()["buildings"]] == [data["bld2"]["id"]]
    # Contractor sees only work orders assigned to its company and its own contractor record/covers.
    assert [w["id"] for w in client.get("/work-orders", headers=headers_contractor).json()["work_orders"]] == [data["wo1"]["id"]]
    contractors = client.get("/contractors", headers=headers_contractor).json()["contractors"]
    assert [c["id"] for c in contractors] == [data["contractor"]["id"]]
    assert client.get(f"/contractors/{data['contractor']['id']}/covers", headers=headers_contractor).status_code == 200

    # Field-level redaction: owner sees only name/id of the contractor; contractor sees only name/id of the owner.
    owner_view_of_contractor = client.get("/contractors", headers=headers_owner1).json()["contractors"][0]
    assert "contact_email" not in owner_view_of_contractor and "phone" not in owner_view_of_contractor
    assert "trade_licence_no" not in owner_view_of_contractor
    contractor_view_of_owner = client.get("/owners", headers=headers_contractor).json()["owners"][0]
    assert "contact_email" not in contractor_view_of_owner and "trn" not in contractor_view_of_owner
    assert "billing_address" not in contractor_view_of_owner
    # Non-manager user list is only their own profile.
    users = client.get("/users", headers=headers_contractor).json()["users"]
    assert len(users) == 1 and users[0]["email"] == "contractor.user@coolfix.ae"
    # Files: owner 1 can open the cover scan only if it belongs to the decision they may see; another owner cannot.
    assert client.get(f"/files/{data['cover']['file_id']}", headers=headers_owner2).status_code == 404
