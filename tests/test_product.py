"""The three prototype features, exercised over the live HTTP surface."""

from __future__ import annotations

import os

from fastapi.testclient import TestClient

from app.main import app

AUTH = {"Authorization": "Bearer " + os.environ.get("PLATFORM_TOKEN", "dev-local-token")}


def _client():
    return TestClient(app)


def test_project_register_and_open_items_dashboard():
    with _client() as client:
        created = client.post("/v1/project_site_register", headers=AUTH, json={
            "name": "Test Site 12", "site_address": "12 Collins St",
            "suburb": "Melbourne", "client": "Acme", "start_date": "2026-01-05",
            "stage": "construction",
        })
        assert created.status_code == 200
        project = created.json()["record"]
        assert project["id"]

        defect = client.post("/v1/defects_site_qa_log", headers=AUTH, json={
            "description": "Slab honeycomb", "trade": "structural",
            "priority": "high", "status": "open", "project": "Test Site 12",
            "level_or_grid": "L1 / B2",
        })
        assert defect.status_code == 200
        assert defect.json()["record"]["status"] == "open"

        items = client.get(
            "/v1/project_site_register/%s/open-items" % project["id"], headers=AUTH
        )
        assert items.status_code == 200
        assert any(row["description"] == "Slab honeycomb" for row in items.json()["items"])


def test_defect_filters_and_csv_export():
    with _client() as client:
        client.post("/v1/defects_site_qa_log", headers=AUTH, json={
            "description": "Door closer missing", "trade": "architectural",
            "status": "open", "priority": "low",
        })
        open_rows = client.get(
            "/v1/defects_site_qa_log?status=open", headers=AUTH
        ).json()["items"]
        assert open_rows and all(row["status"] == "open" for row in open_rows)

        exported = client.get("/v1/defects_site_qa_log/export?status=open", headers=AUTH)
        assert exported.status_code == 200
        assert exported.headers["content-type"].startswith("text/csv")
        assert "description" in exported.text.splitlines()[0]


def test_document_qa_is_grounded_and_refuses_when_absent():
    with _client() as client:
        answered = client.post("/v1/document_qa_grounded", headers=AUTH, json={
            "question": "What is the slab thickness?",
            "documents": [{"text": "The ground slab is 150 mm thick.", "source": "S-201", "page": 3}],
        })
        assert answered.status_code == 200
        body = answered.json()
        assert body["grounded"]["answer"].startswith("The ground slab")
        assert body["grounded"]["source_document"] == "S-201"
        assert body["grounded"]["source_page"] == 3

        refused = client.post("/v1/document_qa_grounded", headers=AUTH, json={
            "question": "What colour is the roof?", "documents": [],
        })
        assert refused.status_code == 200
        assert refused.json()["grounded"]["refused"] is True


def test_upload_storage_and_login_are_real():
    with _client() as client:
        stored = client.post("/v1/upload_file_storage", headers=AUTH, json={
            "filename": "ITP-01.pdf", "content": "inspection and test plan",
            "content_type": "application/pdf", "purpose": "itp",
        })
        assert stored.status_code == 200
        assert stored.json()["record"]["file_id"]

        account = client.post("/v1/team_accounts_login", headers=AUTH, json={
            "email": "supervisor@example.com", "password": "correct-horse",
            "role": "site_supervisor", "organisation": "Site team", "mode": "create_account",
        })
        assert account.status_code == 200
        record = account.json()["record"]
        assert record["password_hash"] and record["salt"]
        assert "password" not in {k for k, v in record.items() if v}
