"""One test per customer requirement, each building its own input.

These exercise the HTTP surface the console drives, with the platform token
the suite provisions. No test weakens a validation to go green.
"""

from __future__ import annotations

import os

from fastapi.testclient import TestClient

from app.main import app

TOKEN = os.environ.get("PLATFORM_TOKEN", "dev-local-token")
AUTH = {"Authorization": "Bearer " + TOKEN}


def _client():
    return TestClient(app)


def test_customer_enquiry_captures_details_and_notes():
    with _client() as client:
        resp = client.post("/v1/customer_records", headers=AUTH, json={
            "full_name": "Ari Fielding",
            "phone": "0400111222",
            "email": "ari@example.com",
            "service_address": "12 Wickham St, Brisbane",
            "notes": "two flights of stairs",
        })
        assert resp.status_code == 200
        body = resp.json()
        assert body["ok"] is True
        assert body["record"]["service_address"] == "12 Wickham St, Brisbane"
        assert body["record"]["notes"] == "two flights of stairs"


def test_repeat_customer_is_recognised_not_duplicated():
    with _client() as client:
        payload = {"full_name": "Nia Brooke", "phone": "0400333444",
                   "email": "nia@example.com", "service_address": "9 Enoggera Rd",
                   "notes": ""}
        first = client.post("/v1/customer_records", headers=AUTH, json=payload)
        second = client.post("/v1/customer_records", headers=AUTH,
                             json=dict(payload, full_name="Nia B."))
        assert first.json()["ok"] is True
        assert second.json()["ok"] is True
        assert second.json()["id"] == first.json()["id"]
        listed = client.get("/v1/customer_records", headers=AUTH).json()["items"]
        assert sum(1 for row in listed if row.get("email") == "nia@example.com") == 1


def test_booking_records_service_property_time_price_and_status():
    with _client() as client:
        resp = client.post("/v1/booking_management", headers=AUTH, json={
            "customer_id": "cust-1", "contractor_id": "contractor-1",
            "service": "carpet steam clean", "property_type": "house",
            "rooms": 3, "requested_at": "2026-12-10T09:00:00",
            "price": 240.0, "status": "quoted", "notes": "pet stains",
        })
        body = resp.json()
        assert body["ok"] is True
        assert body["record"]["status"] == "quoted"
        assert body["record"]["rooms"] == 3
        assert body["lifecycle_state"] == "offered"


def test_booking_status_outside_lifecycle_is_refused():
    with _client() as client:
        resp = client.post("/v1/booking_management", headers=AUTH, json={
            "customer_id": "cust-1", "service": "stain treatment", "rooms": 1,
            "requested_at": "2026-12-10T09:00:00", "price": 80.0,
            "status": "cancelled_by_robot",
        })
        assert resp.status_code == 422
        assert resp.json()["rejected_field"] == "status"
        assert "enquiry" in resp.json()["allowed_values"]


def test_contractor_roster_registers_a_contractor():
    with _client() as client:
        resp = client.post("/v1/contractor_roster", headers=AUTH, json={
            "full_name": "Sam Okafor", "phone": "0400555666",
            "email": "sam@example.com", "service_area": "Northside",
            "capacity": 2, "active": True, "specialties": "steam, stain",
        })
        body = resp.json()
        assert body["ok"] is True
        assert body["vendor_id"] == "sam-okafor"


def test_office_dispatch_assigns_a_job_to_a_contractor():
    with _client() as client:
        resp = client.post("/v1/office_dispatch_view", headers=AUTH, json={
            "booking_id": "book-42", "contractor_id": "sam-okafor",
            "requested_at": "2026-12-11T13:00:00", "suburb": "Chermside",
            "status": "assigned", "job_id": "job-42",
            "required_skill": "carpet_cleaning",
        })
        body = resp.json()
        assert body["ok"] is True
        assert body["assigned"] is True
        assert body["assignment_mode"] == "office_assign"


def test_quote_generates_document_and_withholds_unset_tax():
    with _client() as client:
        resp = client.post("/v1/quotes_and_invoices", headers=AUTH, json={
            "booking_id": "book-42", "customer_id": "cust-1",
            "service": "carpet steam clean", "rooms": 2, "price": 200.0,
            "tax_treatment": "exclusive", "document_type": "quote",
        })
        body = resp.json()
        assert body["ok"] is True
        document = body["document"]
        assert document["subtotal"] == 200.0
        assert document["type"] == "quote"
        # No tax rate is declared in this deployment: no figure is invented.
        assert document["tax_amount"] is None
        assert document["total"] is None
        assert "PLATFORM_TAX_RATE" in document["tax_status"]


def test_quote_charges_tax_when_the_operator_sets_a_rate(monkeypatch):
    monkeypatch.setenv("PLATFORM_TAX_RATE", "0.1")
    with _client() as client:
        resp = client.post("/v1/quotes_and_invoices", headers=AUTH, json={
            "booking_id": "book-43", "price": 100.0, "tax_treatment": "exclusive",
            "document_type": "invoice",
        })
        document = resp.json()["document"]
        assert document["tax_amount"] == 10.0
        assert document["total"] == 110.0


def test_contractor_field_view_returns_address_and_contact():
    with _client() as client:
        resp = client.post("/v1/contractor_field_view", headers=AUTH, json={
            "contractor_id": "sam-okafor", "booking_id": "book-42",
            "service_address": "9 Enoggera Rd", "contact_phone": "0400333444",
            "requested_at": "2026-12-11T13:00:00", "status": "booked",
        })
        body = resp.json()
        assert body["ok"] is True
        assert body["record"]["service_address"] == "9 Enoggera Rd"
        assert body["record"]["contact_phone"] == "0400333444"


def test_claim_pool_is_the_marked_option_beside_office_assignment():
    with _client() as client:
        resp = client.post("/v1/claim_pool_mode_optional", headers=AUTH, json={
            "booking_id": "book-44", "contractor_id": "sam-okafor",
            "offer_amount": 150.0, "mode": "claim_pool", "status": "offered",
        })
        body = resp.json()
        assert body["ok"] is True
        assert body["claim_path_enabled"] is True
        assert body["record"]["mode"] == "claim_pool"


def test_uploaded_price_list_answers_with_a_source():
    with _client() as client:
        content = ("Carpet steam clean - $55 per room\n"
                   "Stain treatment - $40 per room\n"
                   "Stairs - $3 per step\n")
        resp = client.post("/v1/document_upload_and_price_list", headers=AUTH, json={
            "filename": "price-list.txt", "content": content,
            "question": "stain treatment price",
        })
        body = resp.json()
        assert body["ok"] is True
        assert body["document_id"]
        answer = body["answer"]
        assert answer["authority"] == "2 documents"
        assert answer["sources"]
        assert "Stain treatment" in answer["answer"]
        assert answer["sources"][0]["document_id"] == body["document_id"]


def test_documents_are_content_addressed_and_immutable():
    with _client() as client:
        one = client.post("/v1/document_upload_and_price_list", headers=AUTH, json={
            "filename": "menu.txt", "content": "Steam clean $50\n"}).json()
        two = client.post("/v1/document_upload_and_price_list", headers=AUTH, json={
            "filename": "menu.txt", "content": "Steam clean $60\n"}).json()
        assert one["document_id"] != two["document_id"]
        listed = client.get("/v1/document_upload_and_price_list", headers=AUTH).json()["items"]
        ids = {row.get("document_id") for row in listed}
        assert one["document_id"] in ids and two["document_id"] in ids


def test_every_route_requires_a_bearer_token():
    with _client() as client:
        for path in ("/v1/customer_records", "/v1/booking_management", "/v1/capabilities"):
            assert client.get(path).status_code == 401
        assert client.post("/v1/customer_records", json={}).status_code == 401


def test_missing_required_field_is_refused_with_422():
    with _client() as client:
        resp = client.post("/v1/customer_records", headers=AUTH,
                           json={"full_name": "No Contact"})
        assert resp.status_code == 422
        body = resp.json()
        assert body["rejected_field"] == "phone"
        assert body["rejection_reason"] == "missing_required"


def test_tenancy_is_resolved_from_the_principal():
    other = os.environ.get("PLATFORM_TOKEN_B")
    if not other:
        return
    with _client() as client:
        created = client.post("/v1/customer_records", headers=AUTH, json={
            "full_name": "Tenant A", "phone": "0400000001",
            "email": "a@example.com", "service_address": "A St"}).json()
        other_auth = {"Authorization": "Bearer " + other}
        hidden = client.get("/v1/customer_records/" + str(created["id"]), headers=other_auth)
        assert hidden.status_code == 404


def test_quote_without_a_price_carries_no_invented_figure():
    with _client() as client:
        resp = client.post("/v1/quotes_and_invoices", headers=AUTH, json={
            "booking_id": "book-45", "service": "stain treatment",
            "tax_treatment": "exclusive", "document_type": "quote",
        })
        document = resp.json()["document"]
        assert resp.json()["ok"] is True
        assert document["subtotal"] is None
        assert document["tax_amount"] is None
        assert document["total"] is None
        assert document["deposit"] is None
        assert "withheld" in document["subtotal_status"]


def test_quote_names_the_kernel_source_of_each_figure(monkeypatch):
    monkeypatch.setenv("PLATFORM_TAX_RATE", "0.1")
    monkeypatch.setenv("PLATFORM_RATE_DEPOSIT", "0.2")
    with _client() as client:
        resp = client.post("/v1/quotes_and_invoices", headers=AUTH, json={
            "booking_id": "book-46", "price": 250.0,
            "tax_treatment": "exclusive", "document_type": "invoice",
        })
        document = resp.json()["document"]
        assert document["tax_amount"] == 25.0
        assert document["total"] == 275.0
        assert document["deposit"] == 50.0
        sources = {row["figure"]: row["source"] for row in document["authority"]}
        assert sources["tax_amount"] == "kernel:universal:tax_amount_v1"
        assert sources["total"] == "kernel:universal:gross_from_net_v1"
        assert sources["deposit"] == "setting:PLATFORM_RATE_DEPOSIT"


def test_dispatch_ranks_the_contractor_who_fits_the_job():
    with _client() as client:
        for person in (
            {"full_name": "Near Fit", "phone": "0400777001", "email": "nf@example.com",
             "service_area": "Westside", "capacity": 3, "active": True,
             "specialties": "carpet steam clean"},
            {"full_name": "Far Mismatch", "phone": "0400777002", "email": "fm@example.com",
             "service_area": "Eastside", "capacity": 3, "active": True,
             "specialties": "window wash"},
        ):
            assert client.post("/v1/contractor_roster", headers=AUTH,
                               json=person).json()["ok"] is True
        body = client.post("/v1/office_dispatch_view", headers=AUTH, json={
            "booking_id": "book-rank", "requested_at": "2026-12-12T08:00:00",
            "suburb": "Westside", "status": "assigned",
            "required_skill": "carpet steam clean",
        }).json()
        assert body["ok"] is True
        top = body["candidates"][0]
        assert top["full_name"] == "Near Fit"
        assert top["area_match"] is True
        assert top["skill_match"] is True
        assert body["chosen"] is not None


def test_field_view_lists_the_jobs_with_the_customer_contact():
    with _client() as client:
        customer = client.post("/v1/customer_records", headers=AUTH, json={
            "full_name": "Field Client", "phone": "0400888999",
            "email": "field@example.com", "service_address": "77 Field Rd",
        }).json()
        booking = client.post("/v1/booking_management", headers=AUTH, json={
            "customer_id": str(customer["id"]), "contractor_id": "field-worker",
            "service": "carpet steam clean", "property_type": "unit", "rooms": 2,
            "requested_at": "2026-12-13T09:30:00", "price": 150.0,
            "status": "booked",
        }).json()
        body = client.post("/v1/contractor_field_view", headers=AUTH, json={
            "contractor_id": "field-worker",
        }).json()
        assert body["ok"] is True
        assert body["job_count"] >= 1
        job = next(row for row in body["jobs"] if row["booking_id"] == booking["id"])
        assert job["service_address"] == "77 Field Rd"
        assert job["contact_phone"] == "0400888999"


def test_config_reports_a_setting_status_and_its_environment_name():
    with _client() as client:
        body = client.post("/v1/config", headers=AUTH, json={
            "key": "PLATFORM_TAX_RATE", "namespace": "pricing", "value": "0.1",
        }).json()
        assert body["ok"] is True
        assert body["setting_ref"] == "pricing:PLATFORM_TAX_RATE"
        assert body["env_name"] == "PLATFORM_TAX_RATE"
        assert body["status"] == "configured"
        assert body["record"]["value"] == "0.1"


def test_price_list_yields_priced_items_with_their_lines():
    with _client() as client:
        body = client.post("/v1/document_upload_and_price_list", headers=AUTH, json={
            "filename": "menu-2026.txt",
            "content": ("Carpet steam clean - $55 per room\n"
                        "Stain treatment - $40 per room\n"
                        "Call-out fee $25 each\n"),
        }).json()
        assert body["ok"] is True
        items = body["price_items"]
        assert len(items) == 3
        first = items[0]
        assert "Carpet steam clean" in first["label"]
        assert first["amount"] == 55.0
        assert first["document_id"] == body["document_id"]
        assert first["line_start"] == 1 and first["line_end"] == 1
        assert items[2]["line_start"] == 3


def test_config_reports_an_undeclared_setting_instead_of_raising():
    """A key nobody declared still gets a described answer, not a crash."""
    with _client() as client:
        declared = client.post("/v1/config", headers=AUTH, json={
            "key": "SOME_OPERATOR_SETTING", "namespace": "business",
            "value": "anything",
        }).json()
        assert declared["ok"] is True
        assert declared["known"] is False
        assert declared["configured"] is True
        assert declared["source"] == "declared record"

        absent = client.post("/v1/config", headers=AUTH, json={
            "key": "SOME_OPERATOR_SETTING", "namespace": "business", "value": "",
        }).json()
        assert absent["ok"] is True
        assert absent["configured"] is False
        assert absent["status"] == "unknown setting"
        assert absent["source"] == "unknown"


def test_dispatch_board_buckets_each_job_from_its_own_status():
    """The board reads a job's status into a stage, not back out as an echo."""
    payload = {
        "booking_id": "book-bucket", "contractor_id": "sam-okafor",
        "job_id": "job-bucket", "requested_at": "2026-12-11T13:00:00",
        "required_skill": "carpet_cleaning", "suburb": "Chermside",
    }
    with _client() as client:
        intake = client.post("/v1/office_dispatch_view", headers=AUTH,
                             json={**payload, "status": "incoming"}).json()
        scheduled = client.post("/v1/office_dispatch_view", headers=AUTH,
                                json={**payload, "status": "upcoming"}).json()
        closed = client.post("/v1/office_dispatch_view", headers=AUTH,
                             json={**payload, "status": "completed"}).json()
    assert intake["stage"] == "intake"
    assert scheduled["stage"] == "scheduled"
    assert closed["stage"] == "closed"
    assert closed["next_action"] == "none"
    assert intake["stage"] != scheduled["stage"]


def test_dispatch_leaves_an_unnamed_job_to_be_assigned():
    with _client() as client:
        body = client.post("/v1/office_dispatch_view", headers=AUTH, json={
            "booking_id": "book-open", "requested_at": "2026-12-12T09:00:00",
            "suburb": "Chermside", "status": "upcoming", "job_id": "job-open",
            "required_skill": "carpet_cleaning",
        }).json()
    assert body["ok"] is True
    assert body["assigned"] is False
    assert body["next_action"] == "assign"
    assert body["stage"] == "scheduled"


# ---------------------------------------------------------------------------
# Document slot, dispatch board, claim pool and field scoping
# ---------------------------------------------------------------------------

def _create_customer_and_booking(client, *, contractor_id="field-worker",
                                 price=175.0):
    customer = client.post("/v1/customer_records", headers=AUTH, json={
        "full_name": "Rag Client", "phone": "0400999000",
        "email": "rag@example.com", "service_address": "5 Source Rd",
        "notes": "price list from the office",
    }).json()
    payload = {
        "customer_id": str(customer["id"]),
        "service": "carpet steam clean", "property_type": "house", "rooms": 3,
        "requested_at": "2026-12-20T09:00:00", "price": price,
        "status": "booked",
    }
    if contractor_id is not None:
        payload["contractor_id"] = contractor_id
    booking = client.post("/v1/booking_management", headers=AUTH, json=payload).json()
    return customer, booking


def test_quote_is_generated_from_the_persisted_booking():
    """A quote from a booking carries the booking's own price and customer."""
    with _client() as client:
        customer, booking = _create_customer_and_booking(client, price=240.0)
        body = client.post("/v1/quotes_and_invoices", headers=AUTH, json={
            "booking_id": str(booking["id"]),
            "document_type": "invoice",
            "tax_treatment": "exclusive",
        }).json()
    assert body["ok"] is True
    assert body["generated_from_booking"] is True
    document = body["document"]
    assert document["subtotal"] == 240.0
    assert document["customer_id"] == str(customer["id"])
    assert document["customer_name"] == "Rag Client"
    assert document["booking_source"] == "booking:" + str(booking["id"])
    sources = {row["figure"]: row["source"] for row in document["authority"]}
    assert sources["subtotal"].startswith("booking:")


def test_rag_ingest_is_content_addressed_and_answers_with_sources():
    import hashlib

    text = ("Carpet steam clean - $95 per room\n\n"
            "Stain treatment - $120 per room\n\n"
            "Pre-vacuum every area before steam cleaning.")
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    with _client() as client:
        first = client.post("/v1/rag/ingest", headers=AUTH, json={
            "filename": "price-list.txt", "content": text,
        }).json()
        second = client.post("/v1/rag/ingest", headers=AUTH, json={
            "filename": "price-list-renamed.txt", "content": text,
        }).json()
        answer = client.post("/v1/rag/query", headers=AUTH, json={
            "question": "stain treatment price",
        }).json()
        document = client.get("/v1/rag/documents/" + digest, headers=AUTH).json()
    assert first["document_id"] == digest
    assert first["immutable"] is True
    # The same bytes are the same immutable document, never a second version.
    assert second["reused"] is True
    assert second["document_id"] == digest
    assert second["record"]["id"] == first["record"]["id"]
    assert "Stain treatment" in answer["answer"]
    source = answer["sources"][0]
    assert source["document_id"] == digest
    assert source["record_id"] == first["record"]["id"]
    assert source["line_start"] >= 1
    assert answer["authority"]
    # A document is retrievable by its content address, with line references.
    assert document["document_id"] == digest
    lines = {chunk["line_start"] for chunk in document["chunks"]}
    assert 2 in lines


def test_dispatch_board_lists_incoming_and_upcoming_jobs():
    with _client() as client:
        customer, booking = _create_customer_and_booking(client, contractor_id=None,
                                                         price=310.0)
        client.post("/v1/office_dispatch_view", headers=AUTH, json={
            "booking_id": str(booking["id"]),
            "requested_at": "2026-12-21T08:00:00", "suburb": "Westside",
            "status": "upcoming", "job_id": "job-board",
            "required_skill": "carpet steam clean",
        })
        body = client.get("/v1/office_dispatch_view", headers=AUTH).json()
    board = body["board"]
    line = next(row for row in board if str(row["booking_id"]) == str(booking["id"]))
    assert line["customer_name"] == "Rag Client"
    assert line["service"] == "carpet steam clean"
    assert line["price"] == 310.0
    assert line["stage"] == "scheduled"
    assert line["next_action"] == "assign"
    assert any(str(row["booking_id"]) == str(booking["id"])
               for row in body["upcoming"])


def test_claim_pool_accepts_one_contractor_after_an_offer():
    with _client() as client:
        offer = client.post("/v1/claim_pool_mode_optional", headers=AUTH, json={
            "booking_id": "pool-book-1", "mode": "claim_pool",
            "operation": "offer", "offer_amount": 130.0,
        }).json()
        first = client.post("/v1/claim_pool_mode_optional", headers=AUTH, json={
            "booking_id": "pool-book-1", "mode": "claim_pool",
            "operation": "accept", "contractor_id": "first-taker",
            "offer_amount": 130.0,
        }).json()
        second = client.post("/v1/claim_pool_mode_optional", headers=AUTH, json={
            "booking_id": "pool-book-1", "mode": "claim_pool",
            "operation": "accept", "contractor_id": "second-taker",
            "offer_amount": 130.0,
        }).json()
    assert offer["ok"] is True
    assert offer["claim_path_enabled"] is True
    assert offer["record"]["mode"] == "claim_pool"
    assert first["ok"] is True
    assert first["accepted"] is True
    assert first["claimed_by"] == "first-taker"
    assert second["ok"] is False
    assert "already accepted" in second["error"]


def test_contractor_key_scopes_the_field_view(monkeypatch):
    monkeypatch.setenv("CONTRACTOR_TOKENS", "ctok-a:7,ctok-b:8")
    with _client() as client:
        _create_customer_and_booking(client, contractor_id="7")
        own = client.post("/v1/contractor_field_view", headers=AUTH, json={
            "access_token": "ctok-a",
        }).json()
        other = client.post("/v1/contractor_field_view", headers=AUTH, json={
            "access_token": "ctok-a", "contractor_id": "8",
        }).json()
        unlisted = client.post("/v1/contractor_field_view", headers=AUTH, json={
            "access_token": "ctok-c",
        }).json()
    assert own["ok"] is True
    assert own["scoped_to_token"] is True
    assert own["job_count"] >= 1
    assert all(job["contractor_id"] == "7" for job in own["jobs"])
    assert other["ok"] is False
    assert "own jobs" in other["error"]
    assert unlisted["ok"] is False
    assert "not recognised" in unlisted["error"]


def test_repeat_customer_is_recognised_by_service_address():
    """An enquiry with new contact details at a known address is the same
    customer, not a second record."""
    with _client() as client:
        first = client.post("/v1/customer_records", headers=AUTH, json={
            "full_name": "Address Match", "phone": "0400555000",
            "email": "address@example.com",
            "service_address": "41 Known St, Kelvin Grove", "notes": "",
        }).json()
        second = client.post("/v1/customer_records", headers=AUTH, json={
            "full_name": "A. Match", "phone": "0400555999",
            "email": "new-number@example.com",
            "service_address": "41 Known St, Kelvin Grove", "notes": "called again",
        }).json()
    assert second["ok"] is True
    assert second.get("repeat_customer") is True
    assert second["id"] == first["id"]


def test_rag_query_is_reachable_over_get_and_documents_are_listed():
    """The documented GET surfaces are not captured by /v1/{cap}/{id}."""
    text = "Deep clean three seater - $140 each\n\nUse low-moisture extraction."
    with _client() as client:
        ingested = client.post("/v1/rag/ingest", headers=AUTH, json={
            "filename": "menu.txt", "content": text,
        }).json()
        listed = client.get("/v1/rag/documents", headers=AUTH)
        queried = client.get("/v1/rag/query", headers=AUTH,
                             params={"q": "deep clean three seater"})
    assert listed.status_code == 200
    assert any(row["document_id"] == ingested["document_id"]
               for row in listed.json()["items"])
    assert queried.status_code == 200
    body = queried.json()
    assert "three seater" in body["answer"]
    assert body["sources"][0]["document_id"] == ingested["document_id"]


def test_dispatch_board_shows_the_latest_assignment():
    with _client() as client:
        customer, booking = _create_customer_and_booking(client, contractor_id=None)
        client.post("/v1/office_dispatch_view", headers=AUTH, json={
            "booking_id": str(booking["id"]),
            "requested_at": "2026-12-22T08:00:00", "status": "upcoming",
            "job_id": "job-latest", "required_skill": "carpet steam clean",
        })
        client.post("/v1/office_dispatch_view", headers=AUTH, json={
            "booking_id": str(booking["id"]), "contractor_id": "7",
            "requested_at": "2026-12-22T08:00:00", "status": "assigned",
            "job_id": "job-latest", "required_skill": "carpet steam clean",
        })
        board = client.get("/v1/office_dispatch_view", headers=AUTH).json()["board"]
    line = next(row for row in board if str(row["booking_id"]) == str(booking["id"]))
    assert line["contractor_id"] == "7"
    assert line["status"] == "assigned"
    assert line["next_action"] == "monitor"


def test_dispatch_never_reports_assigned_without_a_contractor():
    with _client() as client:
        body = client.post("/v1/office_dispatch_view", headers=AUTH, json={
            "booking_id": "book-no-contractor", "requested_at": "2026-12-23T08:00:00",
            "status": "assigned", "job_id": "job-none",
            "required_skill": "carpet steam clean",
        }).json()
    assert body["ok"] is True
    # Either the office picked a real roster contractor, or the row stays
    # unassigned; it is never labelled assigned with nobody tied to it.
    tied = body["record"]["contractor_id"] not in (None, "")
    assert body["assigned"] is tied
    assert not (body["record"]["status"] == "assigned" and not tied)
    if not tied:
        assert body["next_action"] == "assign"


def test_claim_pool_offer_requires_an_amount():
    with _client() as client:
        before = client.get("/v1/claim_pool_mode_optional", headers=AUTH).json()["total"]
        body = client.post("/v1/claim_pool_mode_optional", headers=AUTH, json={
            "booking_id": "pool-no-amount", "mode": "claim_pool",
            "operation": "offer", "offer_amount": 0,
        }).json()
        after = client.get("/v1/claim_pool_mode_optional", headers=AUTH).json()["total"]
    assert body["ok"] is False
    assert "greater than zero" in body["error"]
    assert after == before
