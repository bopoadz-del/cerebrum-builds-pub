import base64
import io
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


def base(client, headers):
    owner = client.post("/owners", headers=headers, json={
        "name": "Al Noor Properties", "contact_email": "owner@alnoor.ae",
        "phone": "+971501234567", "trn": "100123456789",
        "billing_address": "Dubai, UAE", "idempotency_key": "owner-1",
    }).json()
    building = client.post("/buildings", headers=headers, json={
        "owner_id": owner["id"], "name": "Al Noor Tower", "code": "BLD-01",
        "address": "Sheikh Zayed Road, Dubai", "units": 24, "floors": 12,
        "idempotency_key": "bldg-1",
    }).json()
    return owner, building


def download(client, headers, file_id):
    r = client.get(f"/files/{file_id}", headers=headers)
    assert r.status_code == 200, r.text
    return base64.b64decode(r.json()["content_base64"]), r.json()


def test_vat_on_whole_price_credit_note_and_invoice_document_versions(client):
    headers, _ = admin(client)
    owner, building = base(client, headers)
    req = {
        "owner_id": owner["id"], "building_id": building["id"], "invoice_no": "INV-1001",
        "period_start": "2025-01-01", "period_end": "2025-01-31",
        "line_description": "January maintenance", "line_amount": 1000.0,
        "idempotency_key": "invoice-create-1",
    }
    created = client.post("/invoices", headers=headers, json=req)
    assert created.status_code == 200, created.text
    inv = created.json()
    assert inv["subtotal"] == 1000.0 and inv["vat"] == 50.0 and inv["total"] == 1050.0
    assert inv["currency"] == "AED" and inv["status"] == "draft"
    # Same idempotency key returns the same invoice once.
    again = client.post("/invoices", headers=headers, json=req)
    assert again.status_code == 200 and again.json()["id"] == inv["id"]
    # Duplicate invoice number under a new key is refused naming invoice_no.
    dup = client.post("/invoices", headers=headers, json={**req, "idempotency_key": "invoice-create-2"})
    assert dup.status_code == 422 and dup.json().get("field") == "invoice_no"

    issued = client.post(f"/invoices/{inv['id']}/issue", headers=headers)
    assert issued.status_code == 200, issued.text
    issued_body = issued.json()
    assert issued_body["status"] == "issued" and issued_body["document_version"] == 1
    pdf, pdf_meta = download(client, headers, issued_body["pdf_file_id"])
    xlsx, _ = download(client, headers, issued_body["xlsx_file_id"])
    assert pdf[:5] == b"%PDF-" and b"INV-1001" in pdf and b"50.00" in pdf
    assert xlsx[:2] == b"PK"
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(xlsx))
    values = [str(v) for row in wb.active.iter_rows(values_only=True) for v in row if v is not None]
    assert any("INV-1001" in v for v in values)
    assert any("VAT" in v for v in values)
    # Issuing twice does not rewrite or bump the version.
    issued_again = client.post(f"/invoices/{inv['id']}/issue", headers=headers)
    assert issued_again.status_code == 200 and issued_again.json()["document_version"] == 1

    corrected = client.post(f"/invoices/{inv['id']}/corrections", headers=headers, json={
        "field_name": "line_amount", "new_value": "1234.55", "reason": "Correct unit price",
    })
    assert corrected.status_code == 200, corrected.text
    c = corrected.json()
    # 1234.55 * 0.05 = 61.7275, rounded half-up to 61.73.
    assert c["subtotal"] == 1234.55 and c["vat"] == 61.73 and c["total"] == 1296.28
    assert c["document_version"] == 2 and c["latest_pdf_file_id"] != issued_body["pdf_file_id"]
    assert download(client, headers, issued_body["pdf_file_id"])[1]["sha256"] == pdf_meta["sha256"]

    cancelled = client.post(f"/invoices/{inv['id']}/cancel", headers=headers, json={"reason": "Invoice raised in error"})
    assert cancelled.status_code == 200, cancelled.text
    cn = cancelled.json()
    assert cn["status"] == "cancelled" and cn["vat_credited"] == 61.73 and cn["credit_note_no"]
    listed = client.get("/invoices", headers=headers).json()["invoices"]
    credit_notes = [i for i in listed if i["status"] == "credit_note"]
    assert len(credit_notes) == 1
    assert credit_notes[0]["credit_note_for"] == inv["id"]
    assert credit_notes[0]["subtotal"] == -1234.55 and credit_notes[0]["vat"] == -61.73 and credit_notes[0]["total"] == -1296.28
    original = client.get(f"/invoices/{inv['id']}", headers=headers).json()
    assert original["status"] == "cancelled" and original["document_version"] == 3
    cancelled_pdf, _ = download(client, headers, original["latest_pdf_file_id"])
    assert b"CANCELLED" in cancelled_pdf


def test_imports_mapping_dedup_refused_rows_corrections_and_budget_lifecycle(client):
    headers, login = admin(client)
    owner, building = base(client, headers)

    mapping = client.post("/imports/mappings", headers=headers, json={
        "name": "Office costs mapping", "source": "office-sheet",
        "building_column": "building_code", "cost_code_column": "cost_code",
        "period_column": "period", "amount_column": "amount", "currency_column": "currency",
        "idempotency_key": "mapping-create-1",
    })
    assert mapping.status_code == 200, mapping.text
    mappings = client.get("/imports/mappings", headers=headers).json()
    assert mappings["count"] == 1 and mappings["mappings"][0]["name"] == "Office costs mapping"

    csv_text = (
        "building_code,cost_code,period,amount,currency\n"
        "BLD-01,ELEC,2025-01,1000.00,AED\n"
        "BLD-01,ELEC,2025-01,1000.00,AED\n"
        "BLD-01,MECH,2025-01,not-a-number,AED\n"
    ).encode()
    import_form = {"building_column": "building_code", "cost_code_column": "cost_code",
                   "period_column": "period", "amount_column": "amount", "currency_column": "currency",
                   "source": "office-sheet"}
    first = client.post("/imports/costs", headers=headers,
        files={"file": ("costs.csv", csv_text, "text/csv")},
        data={**import_form, "mapping_id": mapping.json()["mapping_id"], "idempotency_key": "cost-import-1"})
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["accepted_rows"] == 1 and body["duplicate_file"] is False
    assert len(body["refused_rows"]) == 1 and "amount" in body["refused_rows"][0]["reason"].lower()
    assert len(body["rows_left_out"]) == 1 and body["rows_left_out"][0]["first_row_number"] == 1
    batch_id = body["batch_id"]
    # Re-uploading the same file (even with a new idempotency key) returns the existing batch once.
    dup = client.post("/imports/costs", headers=headers,
        files={"file": ("costs-again.csv", csv_text, "text/csv")},
        data={**import_form, "idempotency_key": "cost-import-2"})
    assert dup.status_code == 200 and dup.json()["duplicate_file"] is True
    assert dup.json()["batch_id"] == batch_id and dup.json()["accepted_rows"] == 1

    cost_corrected = client.post("/imports/corrections", headers=headers, json={
        "batch_id": batch_id, "row_number": 1, "field_name": "amount",
        "new_value": "1300.00", "reason": "Correct entered amount",
    })
    assert cost_corrected.status_code == 200, cost_corrected.text
    assert cost_corrected.json()["old_value"] == "1000.00" and cost_corrected.json()["new_value"] == "1300.00"

    budget_csv = b"building_code,cost_code,period,amount,currency\nBLD-01,ELEC,2025-01,1200.00,AED\n"
    budget_form = {"building_column": "building_code", "cost_code_column": "cost_code",
                   "period_column": "period", "amount_column": "amount", "currency_column": "currency",
                   "source": "office-budget"}
    b1 = client.post("/imports/budgets", headers=headers,
        files={"file": ("budget.csv", budget_csv, "text/csv")},
        data={**budget_form, "idempotency_key": "budget-import-1"})
    assert b1.status_code == 200, b1.text
    assert b1.json()["version"] == 1 and b1.json()["accepted_rows"] == 1
    budget_id = b1.json()["budget_id"]
    b1dup = client.post("/imports/budgets", headers=headers,
        files={"file": ("budget.csv", budget_csv, "text/csv")},
        data={**budget_form, "idempotency_key": "budget-import-dup"})
    assert b1dup.status_code == 200 and b1dup.json()["duplicate_file"] is True
    assert b1dup.json()["budget_id"] == budget_id

    # Drafter cannot lock their own budget; a second manager can.
    self_lock = client.post(f"/budgets/{budget_id}/lock", headers=headers, json={"note": "Approved by second manager"})
    assert self_lock.status_code == 409 and self_lock.json().get("field") == "approved_by"
    client.post("/admin/users", headers=headers, json={
        "email": "second.manager@example.ae", "password": "SecondPass123!",
        "name": "Second Manager", "role": "office_manager", "idempotency_key": "mgr-2",
    })
    login2 = client.post("/auth/login", json={"email": "second.manager@example.ae", "password": "SecondPass123!"})
    assert login2.status_code == 200
    headers2 = {"Authorization": "Bearer " + login2.json()["access_token"]}
    locked = client.post(f"/budgets/{budget_id}/lock", headers=headers2, json={"note": "Approved by second manager"})
    assert locked.status_code == 200, locked.text
    assert locked.json()["status"] == "locked" and locked.json()["version"] == 1
    assert locked.json()["approved_by"] == login2.json()["user_id"]

    new_version = client.post(f"/budgets/{budget_id}/new-version", headers=headers, json={"note": "New version for approved variation"})
    assert new_version.status_code == 200, new_version.text
    assert new_version.json()["version"] == 2 and new_version.json()["replaces_version"] == 1
    assert new_version.json()["status"] == "draft"
    new_budget_id = new_version.json()["budget_id"]

    commitment = client.post("/budgets/commitments", headers=headers, json={
        "building_id": building["id"], "cost_code": "ELEC", "period": "2025-01",
        "amount": 200.0, "currency": "AED", "commitment_ref": "PO-1001",
        "idempotency_key": "commitment-1",
    })
    assert commitment.status_code == 200, commitment.text
    dup_commit = client.post("/budgets/commitments", headers=headers, json={
        "building_id": building["id"], "cost_code": "ELEC", "period": "2025-01",
        "amount": 200.0, "currency": "AED", "commitment_ref": "PO-1001",
        "idempotency_key": "commitment-2",
    })
    assert dup_commit.status_code == 422 and dup_commit.json().get("field") == "commitment_ref"

    pos = client.get(f"/budgets/{new_budget_id}/position?period=2025-01", headers=headers)
    assert pos.status_code == 200, pos.text
    p = pos.json()
    assert p["budget_total"] == 1200.0 and p["committed_total"] == 200.0 and p["actual_total"] == 1300.0
    assert p["remaining_total"] == -300.0
    bva = client.get("/budget-vs-actual?period=2025-01&building_code=BLD-01", headers=headers)
    assert bva.status_code == 200, bva.text
    v = bva.json()
    assert v["budget_total"] == 1200.0 and v["actual_total"] == 1300.0
    assert v["variance"] == -100.0 and v["over_budget"] is True
    assert any(l["building_code"] == "BLD-01" and l["over_budget"] for l in v["lines"])

    # Audit refuses no required field silently: missing field names the field.
    missing = client.post("/invoices", headers=headers, json={"owner_id": owner["id"]})
    assert missing.status_code == 422 and missing.json().get("field") in {"building_id", "invoice_no", "period_start", "period_end", "line_description", "line_amount", "idempotency_key"}
