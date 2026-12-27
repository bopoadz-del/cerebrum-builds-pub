"""CON101 end-to-end tests written from the requirement words: people, records, steps and final figures."""

from __future__ import annotations

import concurrent.futures
import datetime
import json
import os
import re
import stat
import threading
import time
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from app.main import app

ADMIN_EMAIL = "admin@example.com"
ADMIN_PASSWORD = "Concrete!Pour2024"
ADMIN_NAME = "First Admin"
TENANT_NAME = "Cement Works"
SECOND_EMAIL = "admin2@example.com"
SECOND_PASSWORD = "Second!Admin2024"
SECOND_NAME = "Second Admin"
SECOND_TENANT = "Northside Concrete"
PAST_PLACED = "2024-01-02T08:00:00+00:00"
PAST_CURING_REMOVED = "2024-01-04T10:00:00+00:00"


def headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def ok(response, label: str = ""):
    assert response.status_code == 200, f"{label} {response.status_code}: {response.text}"
    return response.json()


def refused(response, status: int | None = None, contains: str | None = None, label: str = ""):
    assert response.status_code >= 400, f"{label} expected refusal, got {response.status_code}: {response.text}"
    if status is not None:
        assert response.status_code == status, f"{label} {response.status_code}: {response.text}"
    if contains is not None:
        assert contains.lower() in response.text.lower(), f"{label} missing {contains!r}: {response.text}"
    return response


def bootstrap(client: TestClient) -> dict:
    return ok(
        client.post(
            "/api/auth/register-first-admin",
            json={
                "email": ADMIN_EMAIL,
                "name": ADMIN_NAME,
                "password": ADMIN_PASSWORD,
                "tenant_name": TENANT_NAME,
            },
        ),
        "bootstrap",
    )


def sign_in(client: TestClient, email: str = ADMIN_EMAIL, password: str = ADMIN_PASSWORD) -> dict:
    return ok(client.post("/api/auth/sign-in", json={"email": email, "password": password}), "sign-in")


def admin_session(client: TestClient) -> dict:
    admin = bootstrap(client)
    session = sign_in(client)
    return {
        "user_id": admin["user_id"],
        "customer_id": admin["customer_id"],
        "token": session["access_token"],
        "refresh_token": session["refresh_token"],
        "email": ADMIN_EMAIL,
        "password": ADMIN_PASSWORD,
    }


def make_user(
    client: TestClient,
    admin_token: str,
    email: str,
    name: str,
    role: str,
    password: str = "Site!Engineer2024",
) -> dict:
    created = ok(
        client.post(
            "/api/users",
            headers=headers(admin_token),
            json={"email": email, "name": name, "password": password, "role": role},
        ),
        f"create {role}",
    )
    session = sign_in(client, email, password)
    return {
        "user_id": created["user_id"],
        "customer_id": created["customer_id"],
        "email": email,
        "name": name,
        "role": role,
        "password": password,
        "token": session["access_token"],
    }


def open_customer(client: TestClient, admin_token: str) -> dict:
    made = ok(
        client.post(
            "/api/customers",
            headers=headers(admin_token),
            json={
                "name": SECOND_TENANT,
                "admin_email": SECOND_EMAIL,
                "admin_name": SECOND_NAME,
                "admin_password": SECOND_PASSWORD,
            },
        ),
        "open second customer",
    )
    session = sign_in(client, SECOND_EMAIL, SECOND_PASSWORD)
    return {
        "user_id": made["admin_user_id"],
        "customer_id": made["customer_id"],
        "email": SECOND_EMAIL,
        "password": SECOND_PASSWORD,
        "token": session["access_token"],
    }


def create_pour(
    client: TestClient,
    token: str,
    reference: str = "P-001",
    element: str = "Column C2",
    location: str = "Level 1 grid B3",
    mix: str = "C32/40",
    planned_date: str = "2024-01-01",
) -> dict:
    return ok(
        client.post(
            "/api/pours",
            headers=headers(token),
            json={
                "reference": reference,
                "element": element,
                "location": location,
                "mix": mix,
                "planned_date": planned_date,
            },
        ),
        f"create pour {reference}",
    )


def raise_inspection(
    client: TestClient,
    token: str,
    pour_id: str,
    element: str = "Column C2",
    stage: str = "pre_placement",
) -> dict:
    return ok(
        client.post(
            f"/api/pours/{pour_id}/inspections",
            headers=headers(token),
            json={"element": element, "stage": stage},
        ),
        "raise inspection",
    )


def decide_inspection(
    client: TestClient,
    token: str,
    inspection_id: str,
    decision: str = "passed",
    reason: str = "Reinforcement and cover verified",
) -> dict:
    return ok(
        client.post(
            f"/api/inspections/{inspection_id}/decision",
            headers=headers(token),
            json={"decision": decision, "reason": reason},
        ),
        f"decide inspection {decision}",
    )


def place_pour(client: TestClient, token: str, pour_id: str, placed_at: str = PAST_PLACED) -> dict:
    return ok(
        client.post(
            f"/api/pours/{pour_id}/placement",
            headers=headers(token),
            json={"placed_at": placed_at},
        ),
        "place concrete",
    )


def cure_pour(client: TestClient, token: str, pour_id: str) -> dict:
    return ok(client.post(f"/api/pours/{pour_id}/curing", headers=headers(token), json={}), "curing")


def placed_pour(client: TestClient, token: str, reference: str = "P-001") -> dict:
    pour = create_pour(client, token, reference=reference)
    inspection = raise_inspection(client, token, pour["pour_id"])
    decided = decide_inspection(client, token, inspection["inspection_id"], "passed")
    placed = place_pour(client, token, pour["pour_id"])
    return {
        "pour": pour,
        "pour_id": pour["pour_id"],
        "inspection_id": inspection["inspection_id"],
        "decided": decided,
        "placed": placed,
    }


def curing_pour(client: TestClient, token: str, reference: str = "P-001") -> dict:
    built = placed_pour(client, token, reference=reference)
    cured = cure_pour(client, token, built["pour_id"])
    built["cured"] = cured
    return built


def formwork_removed_pour(
    client: TestClient,
    token: str,
    reference: str = "P-001",
    element: str = "Column C2",
) -> dict:
    built = curing_pour(client, token, reference=reference)
    removal = ok(
        client.post(
            f"/api/pours/{built['pour_id']}/removal-requests",
            headers=headers(token),
            json={"element": element, "reason": "Curing period complete; strip to inspect face"},
        ),
        "raise removal",
    )
    decided = ok(
        client.post(
            f"/api/removal-requests/{removal['removal_id']}/decision",
            headers=headers(token),
            json={
                "decision": "approved",
                "element": element,
                "reason": "Curing complete and edges protected",
            },
        ),
        "decide removal",
    )
    removed = ok(
        client.post(
            f"/api/removal-requests/{removal['removal_id']}/complete",
            headers=headers(token),
            json={"removed_at": PAST_CURING_REMOVED},
        ),
        "complete removal",
    )
    built.update(
        {
            "removal_id": removal["removal_id"],
            "removal_decided": decided,
            "removal_completed": removed,
        }
    )
    return built


def add_cylinder_set(
    client: TestClient,
    token: str,
    pour_id: str,
    count: int = 1,
    cast_date: str = "2024-01-01",
    required: float = 30,
    ages: list[int] | None = None,
) -> dict:
    return ok(
        client.post(
            f"/api/pours/{pour_id}/cylinder-sets",
            headers=headers(token),
            json={
                "cylinder_count": count,
                "cast_date": cast_date,
                "required_strength_mpa": required,
                "break_ages_days": ages if ages is not None else [7],
            },
        ),
        "cast cylinder set",
    )


def add_break(
    client: TestClient,
    token: str,
    set_id: str,
    cylinder_number: int = 1,
    strength: float = 35,
    break_date: str = "2024-01-08",
) -> dict:
    return ok(
        client.post(
            f"/api/cylinder-sets/{set_id}/breaks",
            headers=headers(token),
            json={
                "cylinder_number": cylinder_number,
                "strength_mpa": strength,
                "break_date": break_date,
            },
        ),
        "record break",
    )


def raise_ncr(
    client: TestClient,
    token: str,
    pour_id: str,
    requirement: str = "Cover to reinforcement below specified 40 mm",
    kind: str = "inspection",
) -> dict:
    return ok(
        client.post(
            f"/api/pours/{pour_id}/non-conformances",
            headers=headers(token),
            json={"requirement": requirement, "kind": kind},
        ),
        "raise non-conformance",
    )


def closed_pour(client: TestClient, token: str, reference: str = "P-001") -> dict:
    built = formwork_removed_pour(client, token, reference=reference)
    cylinder_set = add_cylinder_set(client, token, built["pour_id"], count=1, ages=[7], required=30)
    brk = add_break(client, token, cylinder_set["cylinder_set_id"], cylinder_number=1, strength=35, break_date="2024-01-08")
    closed = ok(client.post(f"/api/pours/{built['pour_id']}/close", headers=headers(token), json={}), "close pour")
    built.update(
        {
            "cylinder_set_id": cylinder_set["cylinder_set_id"],
            "break_id": brk["break_id"],
            "closed": closed,
        }
    )
    return built


# --------------------------------------------------------------------------------------
# R1-R14
# --------------------------------------------------------------------------------------


def test_r1_pour_reference_unique_per_customer(client):
    admin = admin_session(client)
    first = create_pour(client, admin["token"], reference="P-001")
    duplicate = client.post(
        "/api/pours",
        headers=headers(admin["token"]),
        json={
            "reference": "P-001",
            "element": "Wall W1",
            "location": "Level 2",
            "mix": "C25/30",
            "planned_date": "2024-02-01",
        },
    )
    refused(duplicate, 422, contains="reference", label="duplicate pour reference")
    listing = ok(client.get("/api/pours", headers=headers(admin["token"])))
    assert listing["total"] == 1 and listing["pours"][0]["pour_id"] == first["pour_id"]

    second = open_customer(client, admin["token"])
    other = create_pour(client, second["token"], reference="P-001")
    assert other["reference"] == "P-001" and other["pour_id"] != first["pour_id"]


def test_r2_placement_once_and_correction_not_second_placement(client):
    admin = admin_session(client)
    built = placed_pour(client, admin["token"])
    second = client.post(
        f"/api/pours/{built['pour_id']}/placement",
        headers=headers(admin["token"]),
        json={"placed_at": "2024-01-02T09:30:00+00:00"},
    )
    refused(second, 409, label="second placement")
    current = ok(client.get(f"/api/pours/{built['pour_id']}", headers=headers(admin["token"])))
    assert current["placed_at"] == PAST_PLACED
    correction = ok(
        client.post(
            f"/api/pours/{built['pour_id']}/corrections",
            headers=headers(admin["token"]),
            json={
                "field": "placed_at",
                "new_value": "2024-01-02T09:30:00+00:00",
                "reason": "Placement time corrected from site record",
            },
        ),
        "placed_at correction",
    )
    assert correction["old_value"] == PAST_PLACED
    assert correction["new_value"] == "2024-01-02T09:30:00+00:00"
    after = ok(client.get(f"/api/pours/{built['pour_id']}", headers=headers(admin["token"])))
    assert after["placed_at"] == "2024-01-02T09:30:00+00:00"
    stage_changes = [h for h in after["history"] if h["action_type"] == "transition" and h["new_value"] == "placed"]
    assert len(stage_changes) == 1


def test_r3_pour_moves_forward_only_and_called_off_takes_no_placement(client):
    admin = admin_session(client)
    pour = create_pour(client, admin["token"], reference="P-010")
    skipped = client.post(
        f"/api/pours/{pour['pour_id']}/curing",
        headers=headers(admin["token"]),
        json={},
    )
    refused(skipped, 409, label="skip to curing")
    inspection = raise_inspection(client, admin["token"], pour["pour_id"])
    refused(
        client.post(
            f"/api/pours/{pour['pour_id']}/curing",
            headers=headers(admin["token"]),
            json={},
        ),
        409,
        label="curing before placement",
    )
    decide_inspection(client, admin["token"], inspection["inspection_id"], "passed")
    placed = place_pour(client, admin["token"], pour["pour_id"])
    assert placed["stage"] == "placed"
    refused(
        client.post(
            f"/api/pours/{pour['pour_id']}/placement",
            headers=headers(admin["token"]),
            json={"placed_at": "2024-01-03T08:00:00+00:00"},
        ),
        409,
        label="placement repeated",
    )
    # Repeating curing once is refused too.
    cure_pour(client, admin["token"], pour["pour_id"])
    refused(
        client.post(
            f"/api/pours/{pour['pour_id']}/curing",
            headers=headers(admin["token"]),
            json={},
        ),
        409,
        label="curing repeated",
    )
    # Backward move is refused (no route moves back; trying to close from curing is refused).
    refused(
        client.post(f"/api/pours/{pour['pour_id']}/close", headers=headers(admin["token"]), json={}),
        409,
        label="close from curing",
    )

    called = create_pour(client, admin["token"], reference="P-011")
    called_off = ok(
        client.post(
            f"/api/pours/{called['pour_id']}/call-off",
            headers=headers(admin["token"]),
            json={"reason": "Pour postponed due to weather"},
        ),
        "call off",
    )
    assert called_off["stage"] == "called_off"
    refused(
        client.post(
            f"/api/pours/{called['pour_id']}/placement",
            headers=headers(admin["token"]),
            json={"placed_at": PAST_PLACED},
        ),
        409,
        label="placement on called off pour",
    )


def test_r4_placement_needs_passed_inspection_on_that_pour(client):
    admin = admin_session(client)
    pour = create_pour(client, admin["token"], reference="P-020")
    refused(
        client.post(
            f"/api/pours/{pour['pour_id']}/placement",
            headers=headers(admin["token"]),
            json={"placed_at": PAST_PLACED},
        ),
        409,
        label="placement without inspection",
    )
    refused(
        client.post(
            f"/api/pours/{pour['pour_id']}/inspections",
            headers=headers(admin["token"]),
            json={"stage": "pre_placement"},
        ),
        422,
        contains="element",
        label="inspection missing element",
    )
    refused(
        client.post(
            f"/api/pours/{pour['pour_id']}/inspections",
            headers=headers(admin["token"]),
            json={"element": "Column C2"},
        ),
        422,
        contains="stage",
        label="inspection missing stage",
    )
    inspection = raise_inspection(client, admin["token"], pour["pour_id"])
    decide_inspection(client, admin["token"], inspection["inspection_id"], "refused", "Cover too low")
    refused(
        client.post(
            f"/api/pours/{pour['pour_id']}/placement",
            headers=headers(admin["token"]),
            json={"placed_at": PAST_PLACED},
        ),
        409,
        label="placement after refused inspection",
    )
    other = create_pour(client, admin["token"], reference="P-021")
    other_insp = raise_inspection(client, admin["token"], other["pour_id"])
    decide_inspection(client, admin["token"], other_insp["inspection_id"], "passed")
    refused(
        client.post(
            f"/api/pours/{pour['pour_id']}/placement",
            headers=headers(admin["token"]),
            json={"placed_at": PAST_PLACED},
        ),
        409,
        label="placement on pour opened only by another pour's pass",
    )
    assert ok(client.get(f"/api/pours/{pour['pour_id']}", headers=headers(admin["token"])))["placed_at"] is None


def test_r5_pour_closure_waits_for_every_child(client):
    admin = admin_session(client)
    built = formwork_removed_pour(client, admin["token"], reference="P-030")
    pour_id = built["pour_id"]
    # Cylinder set with a pending cylinder blocks closure.
    cy = add_cylinder_set(client, admin["token"], pour_id, count=1, ages=[7], required=30)
    refused(client.post(f"/api/pours/{pour_id}/close", headers=headers(admin["token"]), json={}), 409, label="close with pending cylinder")
    add_break(client, admin["token"], cy["cylinder_set_id"], 1, 35, "2024-01-08")
    # An open non-conformance blocks closure.
    ncr = raise_ncr(client, admin["token"], pour_id, requirement="Edge chipped", kind="workmanship")
    refused(client.post(f"/api/pours/{pour_id}/close", headers=headers(admin["token"]), json={}), 409, label="close with open NCR")
    # An open inspection blocks closure even when its pour stage is already formwork_removed.
    extra = raise_inspection(client, admin["token"], pour_id, element="Column C2", stage="post_strip")
    refused(client.post(f"/api/pours/{pour_id}/close", headers=headers(admin["token"]), json={}), 409, label="close with open inspection")
    decide_inspection(client, admin["token"], extra["inspection_id"], "passed", "Post-strip check passed")
    ok(
        client.post(
            f"/api/non-conformances/{ncr['ncr_id']}/close-out",
            headers=headers(admin["token"]),
            json={"corrective_action": "Chipped edge repaired and accepted"},
        ),
        "close out NCR",
    )
    closed = ok(client.post(f"/api/pours/{pour_id}/close", headers=headers(admin["token"]), json={}), "close pour")
    assert closed["stage"] == "closed"
    listed = ok(client.get("/api/pours", headers=headers(admin["token"]), params={"state": "closed"}))
    assert listed["total"] == 1 and listed["pours"][0]["pour_id"] == pour_id


def test_r6_called_off_keeps_reason_person_and_takes_no_further_work(client):
    admin = admin_session(client)
    pour = create_pour(client, admin["token"], reference="P-040")
    inspection = raise_inspection(client, admin["token"], pour["pour_id"])
    called = ok(
        client.post(
            f"/api/pours/{pour['pour_id']}/call-off",
            headers=headers(admin["token"]),
            json={"reason": "Pour postponed due to weather"},
        ),
        "call off pour",
    )
    assert called["stage"] == "called_off" and called["called_off_reason"] == "Pour postponed due to weather"
    assert called["called_off_by"] == admin["user_id"]
    fetched = ok(client.get(f"/api/pours/{pour['pour_id']}", headers=headers(admin["token"])))
    assert fetched["called_off_reason"] == "Pour postponed due to weather"
    listed = ok(client.get("/api/pours", headers=headers(admin["token"]), params={"state": "called_off"}))
    assert listed["total"] == 1 and listed["pours"][0]["stage"] == "called_off"
    refused(client.post(f"/api/pours/{pour['pour_id']}/inspections", headers=headers(admin["token"]), json={"element": "C2", "stage": "pre"}), 409, label="inspect called off")
    refused(client.post(f"/api/pours/{pour['pour_id']}/temperature-readings", headers=headers(admin["token"]), json={"taken_at": "2024-01-02T09:00:00+00:00", "point": "North face", "concrete_temp_c": 18, "ambient_temp_c": 12}), 409, label="read called off")
    refused(client.post(f"/api/pours/{pour['pour_id']}/cylinder-sets", headers=headers(admin["token"]), json={"cylinder_count": 1, "cast_date": "2024-01-01", "required_strength_mpa": 30, "break_ages_days": [7]}), 409, label="cylinder set called off")
    refused(client.post(f"/api/pours/{pour['pour_id']}/call-off", headers=headers(admin["token"]), json={"reason": "again"}), 409, label="call off twice")


def test_r7_inspection_decided_once_and_refused_raised_again(client):
    admin = admin_session(client)
    pour = create_pour(client, admin["token"], reference="P-050")
    first = raise_inspection(client, admin["token"], pour["pour_id"])
    decision = decide_inspection(client, admin["token"], first["inspection_id"], "refused", "Cover too low")
    assert decision["status"] == "refused" and decision["decision_reason"] == "Cover too low"
    assert decision["decided_by"] == admin["user_id"] and decision["decided_at"]
    refused(
        client.post(
            f"/api/inspections/{first['inspection_id']}/decision",
            headers=headers(admin["token"]),
            json={"decision": "passed", "reason": "second try"},
        ),
        409,
        label="decide twice",
    )
    read = ok(client.get(f"/api/inspections/{first['inspection_id']}", headers=headers(admin["token"])))
    assert read["status"] == "refused" and read["decision_reason"] == "Cover too low"
    second = raise_inspection(client, admin["token"], pour["pour_id"], element="Column C2", stage="pre_placement")
    assert second["inspection_id"] != first["inspection_id"]
    passed = decide_inspection(client, admin["token"], second["inspection_id"], "passed")
    assert passed["status"] == "passed" and passed["pour_stage"] == "inspection_passed"


def test_r8_inspection_stays_on_pour_and_correction_invalidates_decision(client):
    admin = admin_session(client)
    first_pour = create_pour(client, admin["token"], reference="P-060")
    second_pour = create_pour(client, admin["token"], reference="P-061")
    inspection = raise_inspection(client, admin["token"], first_pour["pour_id"])
    decide_inspection(client, admin["token"], inspection["inspection_id"], "passed")
    refused(
        client.post(
            f"/api/inspections/{inspection['inspection_id']}/corrections",
            headers=headers(admin["token"]),
            json={"field": "pour_id", "new_value": second_pour["pour_id"], "reason": "move"},
        ),
        422,
        contains="field",
        label="move inspection to another pour",
    )
    corrected = ok(
        client.post(
            f"/api/inspections/{inspection['inspection_id']}/corrections",
            headers=headers(admin["token"]),
            json={"field": "element", "new_value": "Column C3", "reason": "Corrected element designation"},
        ),
        "correct inspection element",
    )
    assert corrected["old_value"] == "Column C2" and corrected["new_value"] == "Column C3"
    assert corrected["approval_invalidated"] is True
    read = ok(client.get(f"/api/inspections/{inspection['inspection_id']}", headers=headers(admin["token"])))
    assert read["pour_id"] == first_pour["pour_id"]
    assert read["element"] == "Column C3"
    assert read["status"] == "open" and read["approval_valid"] is False
    refused(
        client.post(
            f"/api/pours/{first_pour['pour_id']}/placement",
            headers=headers(admin["token"]),
            json={"placed_at": PAST_PLACED},
        ),
        409,
        label="placement on invalidated pass",
    )
    redecided = decide_inspection(client, admin["token"], inspection["inspection_id"], "passed", "Re-check passed")
    assert redecided["pour_stage"] == "inspection_passed"
    ok(client.post(f"/api/pours/{first_pour['pour_id']}/placement", headers=headers(admin["token"]), json={"placed_at": PAST_PLACED}), "placement after re-decision")


def test_r9_inspection_needs_existing_open_pour_and_named_fields(client):
    admin = admin_session(client)
    refused(
        client.post(
            "/api/pours/no-such-pour/inspections",
            headers=headers(admin["token"]),
            json={"element": "C2", "stage": "pre"},
        ),
        404,
        label="inspect missing pour",
    )
    pour = create_pour(client, admin["token"], reference="P-070")
    refused(
        client.post(
            f"/api/pours/{pour['pour_id']}/inspections",
            headers=headers(admin["token"]),
            json={"element": "", "stage": ""},
        ),
        422,
        label="inspect with blank fields",
    )
    called = create_pour(client, admin["token"], reference="P-071")
    ok(client.post(f"/api/pours/{called['pour_id']}/call-off", headers=headers(admin["token"]), json={"reason": "Cancelled"}), "call off")
    refused(
        client.post(
            f"/api/pours/{called['pour_id']}/inspections",
            headers=headers(admin["token"]),
            json={"element": "C2", "stage": "pre"},
        ),
        409,
        label="inspect called off pour",
    )
    closed = closed_pour(client, admin["token"], reference="P-072")
    refused(
        client.post(
            f"/api/pours/{closed['pour_id']}/inspections",
            headers=headers(admin["token"]),
            json={"element": "C2", "stage": "pre"},
        ),
        409,
        label="inspect closed pour",
    )


def test_r10_inspection_distinct_decider_and_single_member_fallback(client):
    admin = admin_session(client)
    inspector = make_user(client, admin["token"], "inspector@example.com", "Inspector One", "inspector")
    pour = create_pour(client, admin["token"], reference="P-080")
    inspection = raise_inspection(client, admin["token"], pour["pour_id"])
    refused(
        client.post(
            f"/api/inspections/{inspection['inspection_id']}/decision",
            headers=headers(admin["token"]),
            json={"decision": "passed", "reason": "own decision"},
        ),
        403,
        label="raiser decides own while another eligible exists",
    )
    decided = decide_inspection(client, inspector["token"], inspection["inspection_id"], "passed", "Independent check")
    assert decided["same_person_decision"] is False
    assert decided["decided_by"] == inspector["user_id"]

    second = open_customer(client, admin["token"])
    pour2 = create_pour(client, second["token"], reference="P-081")
    inspection2 = raise_inspection(client, second["token"], pour2["pour_id"])
    sole = decide_inspection(client, second["token"], inspection2["inspection_id"], "passed", "Sole member check")
    assert sole["same_person_decision"] is True


def test_r11_called_off_pour_ends_open_inspections_not_required(client):
    admin = admin_session(client)
    pour = create_pour(client, admin["token"], reference="P-090")
    inspection = raise_inspection(client, admin["token"], pour["pour_id"])
    ok(
        client.post(
            f"/api/pours/{pour['pour_id']}/call-off",
            headers=headers(admin["token"]),
            json={"reason": "Rain stopped the pour"},
        ),
        "call off",
    )
    read = ok(client.get(f"/api/inspections/{inspection['inspection_id']}", headers=headers(admin["token"])))
    assert read["status"] == "not_required"
    assert read["decision_reason"] == "Rain stopped the pour"
    listed = ok(client.get("/api/inspections", headers=headers(admin["token"]), params={"status": "not_required"}))
    assert listed["total"] == 1 and listed["inspections"][0]["inspection_id"] == inspection["inspection_id"]


def test_r12_reading_duplicate_point_refused_and_correction_keeps_old(client):
    admin = admin_session(client)
    built = placed_pour(client, admin["token"], reference="P-100")
    body = {
        "taken_at": "2024-01-02T09:00:00+00:00",
        "point": "North face",
        "concrete_temp_c": 18.5,
        "ambient_temp_c": 12.0,
    }
    first = ok(client.post(f"/api/pours/{built['pour_id']}/temperature-readings", headers=headers(admin["token"]), json=body), "reading")
    duplicate = client.post(f"/api/pours/{built['pour_id']}/temperature-readings", headers=headers(admin["token"]), json={**body, "concrete_temp_c": 19.5})
    refused(duplicate, 422, contains="point", label="duplicate reading")
    readings = ok(client.get(f"/api/pours/{built['pour_id']}/temperature-readings", headers=headers(admin["token"])))
    assert readings["total"] == 1 and readings["readings"][0]["concrete_temp_c"] == 18.5
    corrected = ok(
        client.post(
            f"/api/temperature-readings/{first['reading_id']}/corrections",
            headers=headers(admin["token"]),
            json={"field": "concrete_temp_c", "new_value": "19.0", "reason": "Thermometer re-read"},
        ),
        "reading correction",
    )
    assert corrected["old_value"] == "18.5" and corrected["new_value"] == "19"
    after = ok(client.get(f"/api/pours/{built['pour_id']}/temperature-readings", headers=headers(admin["token"])))
    assert after["total"] == 1 and after["readings"][0]["concrete_temp_c"] == 19.0
    assert after["readings"][0]["history"]


def test_r13_readings_ordered_by_taken_time_and_late_entry_keeps_time(client):
    admin = admin_session(client)
    built = placed_pour(client, admin["token"], reference="P-110")
    token = admin["token"]
    first = ok(client.post(f"/api/pours/{built['pour_id']}/temperature-readings", headers=headers(token), json={"taken_at": "2024-01-02T09:00:00+00:00", "point": "A", "concrete_temp_c": 18, "ambient_temp_c": 10}), "r1")
    second = ok(client.post(f"/api/pours/{built['pour_id']}/temperature-readings", headers=headers(token), json={"taken_at": "2024-01-02T11:00:00+00:00", "point": "B", "concrete_temp_c": 20, "ambient_temp_c": 12}), "r2")
    late = ok(client.post(f"/api/pours/{built['pour_id']}/temperature-readings", headers=headers(token), json={"taken_at": "2024-01-02T08:00:00+00:00", "point": "C", "concrete_temp_c": 17, "ambient_temp_c": 9}), "r3")
    same_time_other_point = ok(client.post(f"/api/pours/{built['pour_id']}/temperature-readings", headers=headers(token), json={"taken_at": "2024-01-02T09:00:00+00:00", "point": "D", "concrete_temp_c": 18.2, "ambient_temp_c": 10}), "r4")
    listed = ok(client.get(f"/api/pours/{built['pour_id']}/temperature-readings", headers=headers(token)))
    times = [r["taken_at"] for r in listed["readings"]]
    assert times == sorted(times)
    assert listed["total"] == 4
    assert listed["readings"][0]["reading_id"] == late["reading_id"]
    assert listed["readings"][0]["taken_at"] == "2024-01-02T08:00:00+00:00"
    at_nine = [r for r in listed["readings"] if r["taken_at"] == "2024-01-02T09:00:00+00:00"]
    assert {r["reading_id"] for r in at_nine} == {first["reading_id"], same_time_other_point["reading_id"]}
    assert first["reading_id"] != late["reading_id"]


def test_r14_reading_requires_placed_time_point_and_range(client):
    admin = admin_session(client)
    pour = create_pour(client, admin["token"], reference="P-120")
    good_time = "2024-01-02T09:00:00+00:00"
    base = {"taken_at": good_time, "point": "North face", "concrete_temp_c": 18, "ambient_temp_c": 10}
    refused(client.post(f"/api/pours/{pour['pour_id']}/temperature-readings", headers=headers(admin["token"]), json=base), 409, label="reading before placed")
    assert ok(client.get(f"/api/pours/{pour['pour_id']}/temperature-readings", headers=headers(admin["token"])))["total"] == 0
    decide_inspection(client, admin["token"], raise_inspection(client, admin["token"], pour["pour_id"])["inspection_id"], "passed")
    place_pour(client, admin["token"], pour["pour_id"])
    missing_point = dict(base)
    missing_point.pop("point")
    refused(client.post(f"/api/pours/{pour['pour_id']}/temperature-readings", headers=headers(admin["token"]), json=missing_point), 422, contains="point", label="missing point")
    missing_time = dict(base)
    missing_time.pop("taken_at")
    refused(client.post(f"/api/pours/{pour['pour_id']}/temperature-readings", headers=headers(admin["token"]), json=missing_time), 422, contains="taken_at", label="missing time")
    refused(client.post(f"/api/pours/{pour['pour_id']}/temperature-readings", headers=headers(admin["token"]), json={**base, "taken_at": "2024-01-02T07:00:00+00:00", "point": "Before placement"}), 422, contains="taken_at", label="reading before placement time")
    future = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=1)).isoformat()
    refused(client.post(f"/api/pours/{pour['pour_id']}/temperature-readings", headers=headers(admin["token"]), json={**base, "taken_at": future}), 422, contains="taken_at", label="future reading")
    refused(client.post(f"/api/pours/{pour['pour_id']}/temperature-readings", headers=headers(admin["token"]), json={**base, "concrete_temp_c": 61}), 422, contains="concrete_temp_c", label="concrete above range")
    refused(client.post(f"/api/pours/{pour['pour_id']}/temperature-readings", headers=headers(admin["token"]), json={**base, "ambient_temp_c": -41}), 422, contains="ambient_temp_c", label="ambient below range")
    assert ok(client.get(f"/api/pours/{pour['pour_id']}/temperature-readings", headers=headers(admin["token"])))["total"] == 0
    accepted = ok(client.post(f"/api/pours/{pour['pour_id']}/temperature-readings", headers=headers(admin["token"]), json={**base, "concrete_temp_c": 60, "ambient_temp_c": -40}), "range endpoints accepted")
    assert accepted["concrete_temp_c"] == 60.0 and accepted["ambient_temp_c"] == -40.0


# --------------------------------------------------------------------------------------
# R15-R28
# --------------------------------------------------------------------------------------


def test_r15_removal_decided_once_by_other_and_names_element_person_reason(client):
    admin = admin_session(client)
    built = placed_pour(client, admin["token"], reference="P-150")
    qm = make_user(client, admin["token"], "qm@example.com", "Quality Manager", "quality_manager", "Quality!Manager2024")
    removal = ok(
        client.post(
            f"/api/pours/{built['pour_id']}/removal-requests",
            headers=headers(admin["token"]),
            json={"element": "Column C2", "reason": "Curing complete"},
        ),
        "raise removal",
    )
    refused(
        client.post(
            f"/api/removal-requests/{removal['removal_id']}/decision",
            headers=headers(admin["token"]),
            json={"decision": "approved", "element": "Column C2", "reason": "own approval"},
        ),
        403,
        label="requester approves own while another eligible exists",
    )
    refused(
        client.post(
            f"/api/removal-requests/{removal['removal_id']}/decision",
            headers=headers(qm["token"]),
            json={"decision": "approved", "element": "Column C9", "reason": "wrong element"},
        ),
        422,
        contains="element",
        label="decision wrong element",
    )
    decided = ok(
        client.post(
            f"/api/removal-requests/{removal['removal_id']}/decision",
            headers=headers(qm["token"]),
            json={"decision": "approved", "element": "Column C2", "reason": "Curing complete and edges protected"},
        ),
        "distinct removal decision",
    )
    assert decided["status"] == "approved" and decided["same_person_decision"] is False
    assert decided["decided_by"] == qm["user_id"]
    assert decided["decision_reason"] == "Curing complete and edges protected"
    refused(
        client.post(
            f"/api/removal-requests/{removal['removal_id']}/decision",
            headers=headers(qm["token"]),
            json={"decision": "refused", "element": "Column C2", "reason": "second decision"},
        ),
        409,
        label="second removal decision",
    )
    read = ok(client.get(f"/api/removal-requests/{removal['removal_id']}", headers=headers(admin["token"])))
    assert read["element"] == "Column C2"
    assert read["decided_by"] == qm["user_id"]
    assert read["decision_reason"] == "Curing complete and edges protected"
    assert read["decided_at"]


def test_r16_formwork_removed_once_record_stays_and_not_repeated(client):
    admin = admin_session(client)
    built = curing_pour(client, admin["token"], reference="P-160")
    removal = ok(
        client.post(
            f"/api/pours/{built['pour_id']}/removal-requests",
            headers=headers(admin["token"]),
            json={"element": "Column C2", "reason": "Curing complete"},
        ),
        "removal request",
    )
    ok(client.post(f"/api/removal-requests/{removal['removal_id']}/decision", headers=headers(admin["token"]), json={"decision": "approved", "element": "Column C2", "reason": "approved"}), "approve removal")
    refused(
        client.post(f"/api/removal-requests/{removal['removal_id']}/complete", headers=headers(admin["token"]), json={"removed_at": "2024-01-01T00:00:00+00:00"}),
        422,
        contains="removed_at",
        label="removal before placement time",
    )
    first = ok(client.post(f"/api/removal-requests/{removal['removal_id']}/complete", headers=headers(admin["token"]), json={"removed_at": PAST_CURING_REMOVED}), "complete removal")
    assert first["status"] == "done" and first["pour_stage"] == "formwork_removed"
    refused(
        client.post(f"/api/removal-requests/{removal['removal_id']}/complete", headers=headers(admin["token"]), json={"removed_at": "2024-01-04T11:00:00+00:00"}),
        409,
        label="repeat completion",
    )
    refused(
        client.post(
            f"/api/pours/{built['pour_id']}/removal-requests",
            headers=headers(admin["token"]),
            json={"element": "Column C2", "reason": "Strip again"},
        ),
        409,
        label="new request for already done element",
    )
    read = ok(client.get(f"/api/removal-requests/{removal['removal_id']}", headers=headers(admin["token"])))
    assert read["status"] == "done" and read["removed_at"] == PAST_CURING_REMOVED


def test_r17_removal_after_placement_tied_to_pour_and_element(client):
    admin = admin_session(client)
    pour = create_pour(client, admin["token"], reference="P-170")
    refused(
        client.post(
            f"/api/pours/{pour['pour_id']}/removal-requests",
            headers=headers(admin["token"]),
            json={"element": "Column C2", "reason": "too early"},
        ),
        409,
        label="removal before placement",
    )
    decide_inspection(client, admin["token"], raise_inspection(client, admin["token"], pour["pour_id"])["inspection_id"], "passed")
    place_pour(client, admin["token"], pour["pour_id"])
    removal = ok(
        client.post(
            f"/api/pours/{pour['pour_id']}/removal-requests",
            headers=headers(admin["token"]),
            json={"element": "Column C2", "reason": "Curing complete"},
        ),
        "removal after placement",
    )
    refused(
        client.post(
            f"/api/removal-requests/{removal['removal_id']}/corrections",
            headers=headers(admin["token"]),
            json={"field": "element", "new_value": "Column C9", "reason": "move element"},
        ),
        422,
        contains="field",
        label="move removal to another element",
    )
    read = ok(client.get(f"/api/removal-requests/{removal['removal_id']}", headers=headers(admin["token"])))
    assert read["pour_id"] == pour["pour_id"] and read["element"] == "Column C2"


def test_r18_no_strip_before_approval_and_request_needs_placement(client):
    admin = admin_session(client)
    built = curing_pour(client, admin["token"], reference="P-180")
    removal = ok(
        client.post(
            f"/api/pours/{built['pour_id']}/removal-requests",
            headers=headers(admin["token"]),
            json={"element": "Column C2", "reason": "Curing complete"},
        ),
        "pending removal",
    )
    refused(
        client.post(
            f"/api/removal-requests/{removal['removal_id']}/complete",
            headers=headers(admin["token"]),
            json={"removed_at": PAST_CURING_REMOVED},
        ),
        409,
        label="strip without approval",
    )
    assert ok(client.get(f"/api/pours/{built['pour_id']}", headers=headers(admin["token"])))["stage"] == "curing"


def test_r19_refused_removal_keeps_reason_and_allows_new_request(client):
    admin = admin_session(client)
    built = placed_pour(client, admin["token"], reference="P-190")
    removal = ok(
        client.post(
            f"/api/pours/{built['pour_id']}/removal-requests",
            headers=headers(admin["token"]),
            json={"element": "Column C2", "reason": "Too soon"},
        ),
        "removal request",
    )
    refused_decision = ok(
        client.post(
            f"/api/removal-requests/{removal['removal_id']}/decision",
            headers=headers(admin["token"]),
            json={"decision": "refused", "element": "Column C2", "reason": "Curing not complete"},
        ),
        "refuse removal",
    )
    assert refused_decision["status"] == "refused"
    read = ok(client.get(f"/api/removal-requests/{removal['removal_id']}", headers=headers(admin["token"])))
    assert read["status"] == "refused" and read["decision_reason"] == "Curing not complete"
    again = ok(
        client.post(
            f"/api/pours/{built['pour_id']}/removal-requests",
            headers=headers(admin["token"]),
            json={"element": "Column C2", "reason": "Now cured"},
        ),
        "new request after refusal",
    )
    assert again["removal_id"] != removal["removal_id"]
    listed = ok(client.get(f"/api/pours/{built['pour_id']}/removal-requests", headers=headers(admin["token"])))
    assert listed["total"] == 2
    assert {row["status"] for row in listed["removals"]} == {"refused", "pending"}


def test_r20_break_once_correction_new_result_and_old_stops_counting(client):
    admin = admin_session(client)
    built = placed_pour(client, admin["token"], reference="P-200")
    cy = add_cylinder_set(client, admin["token"], built["pour_id"], count=1, cast_date="2024-01-01", required=30, ages=[7])
    refused(
        client.post(
            f"/api/cylinder-sets/{cy['cylinder_set_id']}/breaks",
            headers=headers(admin["token"]),
            json={"cylinder_number": 1, "strength_mpa": 35, "break_date": "2023-12-31"},
        ),
        422,
        contains="break_date",
        label="break before casting day",
    )
    original = add_break(client, admin["token"], cy["cylinder_set_id"], 1, 35, "2024-01-08")
    refused(
        client.post(
            f"/api/cylinder-sets/{cy['cylinder_set_id']}/breaks",
            headers=headers(admin["token"]),
            json={"cylinder_number": 1, "strength_mpa": 36, "break_date": "2024-01-08"},
        ),
        409,
        label="overwrite break",
    )
    corrected = ok(
        client.post(
            f"/api/cylinder-breaks/{original['break_id']}/corrections",
            headers=headers(admin["token"]),
            json={"field": "strength_mpa", "new_value": "36", "reason": "Testing machine recalibrated"},
        ),
        "correct break",
    )
    assert corrected["replaced_break_id"] == original["break_id"]
    assert corrected["break_id"] != original["break_id"]
    assert corrected["old_value"] == "35" and corrected["new_value"] == "36"
    assert corrected["changed_by"] == admin["user_id"]
    detail = ok(client.get(f"/api/cylinder-sets/{cy['cylinder_set_id']}", headers=headers(admin["token"])))
    assert len(detail["breaks"]) == 2
    by_id = {b["break_id"]: b for b in detail["breaks"]}
    assert by_id[original["break_id"]]["active"] is False
    assert by_id[corrected["break_id"]]["active"] is True
    assert by_id[corrected["break_id"]]["replaced_break_id"] == original["break_id"]
    history = [h for h in detail["history"] if h["action_type"] == "correction"]
    assert history and history[-1]["old_value"] == "35" and history[-1]["new_value"] == "36"
    # Old replaced 35 no longer counts: requiring 35.5 leaves the active 36 above it, so no NCR is raised.
    re_evaluated = ok(
        client.post(
            f"/api/cylinder-sets/{cy['cylinder_set_id']}/corrections",
            headers=headers(admin["token"]),
            json={"field": "required_strength_mpa", "new_value": "35.5", "reason": "Specification revised"},
        ),
        "required strength correction",
    )
    assert re_evaluated["non_conformances_raised"] == 0
    ncrs = ok(client.get(f"/api/pours/{built['pour_id']}/non-conformances", headers=headers(admin["token"])))
    assert ncrs["total"] == 0


def test_r21_cylinders_count_down_count_and_cast_date_do_not_rise(client):
    admin = admin_session(client)
    built = placed_pour(client, admin["token"], reference="P-210")
    cy = add_cylinder_set(client, admin["token"], built["pour_id"], count=2, cast_date="2024-01-01", required=30, ages=[7, 14])
    add_break(client, admin["token"], cy["cylinder_set_id"], 1, 35, "2024-01-08")
    listing = ok(client.get(f"/api/pours/{built['pour_id']}/cylinder-sets", headers=headers(admin["token"])))
    summary = listing["cylinder_sets"][0]
    assert summary["remaining_cylinders"] == 1 and summary["status"] == "open"
    ok(
        client.post(
            f"/api/cylinder-sets/{cy['cylinder_set_id']}/not-tested",
            headers=headers(admin["token"]),
            json={"cylinder_number": 2, "reason": "Cylinder damaged in transit"},
        ),
        "mark not tested",
    )
    detail = ok(client.get(f"/api/cylinder-sets/{cy['cylinder_set_id']}", headers=headers(admin["token"])))
    assert detail["status"] == "complete"
    assert all(c["status"] in ("broken", "not_tested") for c in detail["cylinders"])
    refused(
        client.post(
            f"/api/cylinder-sets/{cy['cylinder_set_id']}/corrections",
            headers=headers(admin["token"]),
            json={"field": "cylinder_count", "new_value": "3", "reason": "add a cylinder"},
        ),
        422,
        contains="new_value",
        label="cylinder_count rises",
    )
    refused(
        client.post(
            f"/api/cylinder-sets/{cy['cylinder_set_id']}/corrections",
            headers=headers(admin["token"]),
            json={"field": "cast_date", "new_value": "2024-01-02", "reason": "move cast date later"},
        ),
        422,
        contains="new_value",
        label="cast_date rises",
    )
    unchanged = ok(client.get(f"/api/cylinder-sets/{cy['cylinder_set_id']}", headers=headers(admin["token"])))
    assert unchanged["cylinder_count"] == 2 and unchanged["cast_date"] == "2024-01-01"


def test_r22_cylinder_set_rules_after_placement_future_and_break_targets(client):
    admin = admin_session(client)
    pour = create_pour(client, admin["token"], reference="P-220")
    refused(
        client.post(
            f"/api/pours/{pour['pour_id']}/cylinder-sets",
            headers=headers(admin["token"]),
            json={"cylinder_count": 1, "cast_date": "2024-01-01", "required_strength_mpa": 30, "break_ages_days": [7]},
        ),
        409,
        label="cast before placement",
    )
    decide_inspection(client, admin["token"], raise_inspection(client, admin["token"], pour["pour_id"])["inspection_id"], "passed")
    place_pour(client, admin["token"], pour["pour_id"])
    tomorrow = (datetime.datetime.now(datetime.timezone.utc).date() + datetime.timedelta(days=1)).isoformat()
    refused(
        client.post(
            f"/api/pours/{pour['pour_id']}/cylinder-sets",
            headers=headers(admin["token"]),
            json={"cylinder_count": 1, "cast_date": tomorrow, "required_strength_mpa": 30, "break_ages_days": [7]},
        ),
        422,
        contains="cast_date",
        label="future cast date",
    )
    refused(
        client.post(
            f"/api/pours/{pour['pour_id']}/cylinder-sets",
            headers=headers(admin["token"]),
            json={"cylinder_count": 2, "cast_date": "2024-01-01", "required_strength_mpa": 30, "break_ages_days": [7]},
        ),
        422,
        contains="break_ages_days",
        label="ages length mismatch",
    )
    refused(
        client.post(
            "/api/cylinder-sets/no-such-set/breaks",
            headers=headers(admin["token"]),
            json={"cylinder_number": 1, "strength_mpa": 35, "break_date": "2024-01-08"},
        ),
        404,
        label="break on missing set",
    )
    cy = add_cylinder_set(client, admin["token"], pour["pour_id"], count=1, cast_date="2024-01-01", required=30, ages=[7])
    add_break(client, admin["token"], cy["cylinder_set_id"], 1, 35, "2024-01-08")
    refused(
        client.post(
            f"/api/cylinder-sets/{cy['cylinder_set_id']}/breaks",
            headers=headers(admin["token"]),
            json={"cylinder_number": 1, "strength_mpa": 36, "break_date": "2024-01-08"},
        ),
        409,
        label="break on broken cylinder",
    )
    refused(
        client.post(
            f"/api/cylinder-sets/{cy['cylinder_set_id']}/breaks",
            headers=headers(admin["token"]),
            json={"cylinder_number": 2, "strength_mpa": 36, "break_date": "2024-01-08"},
        ),
        422,
        contains="cylinder_number",
        label="break on unknown cylinder",
    )
    refused(
        client.post(
            f"/api/cylinder-sets/{cy['cylinder_set_id']}/not-tested",
            headers=headers(admin["token"]),
            json={"cylinder_number": 1, "reason": "already broken"},
        ),
        409,
        label="not tested on broken cylinder",
    )
    refused(
        client.post(
            f"/api/cylinder-sets/{cy['cylinder_set_id']}/not-tested",
            headers=headers(admin["token"]),
            json={"cylinder_number": 1},
        ),
        422,
        contains="reason",
        label="not tested missing reason",
    )
    # A cast_date earlier than the recorded placement date is accepted.
    assert cy["cast_date"] == "2024-01-01"


def test_r23_set_ends_all_cylinders_and_below_strength_raises_ncr(client):
    admin = admin_session(client)
    built = placed_pour(client, admin["token"], reference="P-230")
    cy = add_cylinder_set(client, admin["token"], built["pour_id"], count=2, cast_date="2024-01-01", required=30, ages=[7, 14])
    below = add_break(client, admin["token"], cy["cylinder_set_id"], cylinder_number=1, strength=20, break_date="2024-01-08")
    assert below["below_required_strength"] is True and below["set_status"] == "open"
    ncrs = ok(client.get(f"/api/pours/{built['pour_id']}/non-conformances", headers=headers(admin["token"])))
    assert ncrs["total"] == 1
    raised = ncrs["non_conformances"][0]
    assert raised["kind"] == "strength" and raised["source_break_id"] == below["break_id"]
    refused(
        client.post(
            f"/api/cylinder-sets/{cy['cylinder_set_id']}/not-tested",
            headers=headers(admin["token"]),
            json={"cylinder_number": 2, "reason": "  "},
        ),
        422,
        contains="reason",
        label="not tested blank reason",
    )
    marked = ok(
        client.post(
            f"/api/cylinder-sets/{cy['cylinder_set_id']}/not-tested",
            headers=headers(admin["token"]),
            json={"cylinder_number": 2, "reason": "Cylinder damaged in transit"},
        ),
        "mark not tested",
    )
    assert marked["set_status"] == "complete"
    detail = ok(client.get(f"/api/cylinder-sets/{cy['cylinder_set_id']}", headers=headers(admin["token"])))
    assert detail["status"] == "complete"
    assert detail["cylinders"][1]["not_tested_reason"] == "Cylinder damaged in transit"
    # The person who raises can decide the automatic strength NCR is not one when sole member, and it stays listed.
    decided = ok(
        client.post(
            f"/api/non-conformances/{raised['ncr_id']}/not-a-non-conformance",
            headers=headers(admin["token"]),
            json={"reason": "Laboratory confirmed a testing machine fault"},
        ),
        "not a non-conformance decision",
    )
    assert decided["status"] == "not_a_non_conformance" and decided["same_person_decision"] is True
    still = ok(client.get(f"/api/non-conformances/{raised['ncr_id']}", headers=headers(admin["token"])))
    assert still["status"] == "not_a_non_conformance" and still["decision_reason"] == "Laboratory confirmed a testing machine fault"


def test_r24_closed_ncr_takes_no_further_work_and_is_listed_until_pour_can_go(client):
    admin = admin_session(client)
    built = placed_pour(client, admin["token"], reference="P-240")
    ncr = raise_ncr(client, admin["token"], built["pour_id"], requirement="Honeycombing on face", kind="workmanship")
    closed = ok(
        client.post(
            f"/api/non-conformances/{ncr['ncr_id']}/close-out",
            headers=headers(admin["token"]),
            json={"corrective_action": "Honeycombing removed and face made good"},
        ),
        "close out",
    )
    assert closed["status"] == "closed"
    refused(
        client.post(
            f"/api/non-conformances/{ncr['ncr_id']}/close-out",
            headers=headers(admin["token"]),
            json={"corrective_action": "Again"},
        ),
        409,
        label="close out twice",
    )
    listed = ok(client.get(f"/api/pours/{built['pour_id']}/non-conformances", headers=headers(admin["token"])))
    assert listed["total"] == 1 and listed["non_conformances"][0]["status"] == "closed"
    # A pour with this NCR resting on it cannot be deleted.
    refused(client.delete(f"/api/pours/{built['pour_id']}", headers=headers(admin["token"])), 409, label="delete pour with NCR")
    still = ok(client.get(f"/api/non-conformances/{ncr['ncr_id']}", headers=headers(admin["token"])))
    assert still["status"] == "closed"
    refused(client.delete(f"/api/non-conformances/{ncr['ncr_id']}", headers=headers(admin["token"])), 405, label="NCR has no delete route")


def test_r25_ncr_history_photo_kept_as_uploaded(client):
    admin = admin_session(client)
    built = placed_pour(client, admin["token"], reference="P-250")
    ncr = raise_ncr(client, admin["token"], built["pour_id"], requirement="Cover below specified 40 mm", kind="inspection")
    corrected = ok(
        client.post(
            f"/api/non-conformances/{ncr['ncr_id']}/corrections",
            headers=headers(admin["token"]),
            json={"field": "requirement", "new_value": "Cover to reinforcement below specified 40 mm", "reason": "Clarified wording"},
        ),
        "NCR correction",
    )
    assert corrected["old_value"] == "Cover below specified 40 mm"
    assert corrected["new_value"] == "Cover to reinforcement below specified 40 mm"
    assert corrected["changed_by"] == admin["user_id"]
    content = b"\x00\x01binary evidence bytes\xff"
    uploaded = ok(
        client.post(
            f"/api/non-conformances/{ncr['ncr_id']}/photo",
            headers=headers(admin["token"]),
            files={"photo": ("cover.jpg", content, "image/jpeg")},
        ),
        "upload photo",
    )
    assert uploaded["photo_owner"] == admin["user_id"] and uploaded["photo_filename"] == "cover.jpg"
    assert len(uploaded["photo_hash"]) == 64
    refused(
        client.post(
            f"/api/non-conformances/{ncr['ncr_id']}/photo",
            headers=headers(admin["token"]),
            files={"photo": ("other.jpg", b"replacement", "image/jpeg")},
        ),
        409,
        label="replace original photo",
    )
    served = client.get(f"/api/non-conformances/{ncr['ncr_id']}/photo", headers=headers(admin["token"]))
    assert served.status_code == 200
    assert served.content == content
    assert served.headers.get("x-photo-hash") == uploaded["photo_hash"]
    detail = ok(client.get(f"/api/non-conformances/{ncr['ncr_id']}", headers=headers(admin["token"])))
    assert detail["photo_hash"] == uploaded["photo_hash"]
    assert detail["photo_uploaded_at"]
    hist = [h for h in detail["history"] if h["action_type"] == "correction"]
    assert hist and hist[0]["old_value"] == "Cover below specified 40 mm"
    # Same file hash on another NCR of the customer is reported.
    second = raise_ncr(client, admin["token"], built["pour_id"], requirement="Second location cover", kind="inspection")
    second_upload = ok(
        client.post(
            f"/api/non-conformances/{second['ncr_id']}/photo",
            headers=headers(admin["token"]),
            files={"photo": ("copy.jpg", content, "image/jpeg")},
        ),
        "second upload same bytes",
    )
    assert second_upload["photo_hash_seen_before"] is True
    assert second_upload["photo_hash_other_ncr_ids"] == [ncr["ncr_id"]]
    detail2 = ok(client.get(f"/api/non-conformances/{second['ncr_id']}", headers=headers(admin["token"])))
    assert detail2["photo_hash_seen_before"] is True
    assert detail2["photo_hash_other_ncr_ids"] == [ncr["ncr_id"]]


def test_r26_ncr_names_pour_requirement_and_source_links(client):
    admin = admin_session(client)
    pour = create_pour(client, admin["token"], reference="P-260")
    refused(
        client.post(f"/api/pours/{pour['pour_id']}/non-conformances", headers=headers(admin["token"]), json={"requirement": "Bad work"}),
        422,
        contains="kind",
        label="NCR missing kind",
    )
    refused(
        client.post(f"/api/pours/{pour['pour_id']}/non-conformances", headers=headers(admin["token"]), json={"kind": "other"}),
        422,
        contains="requirement",
        label="NCR missing requirement",
    )
    refused(client.post("/api/pours/no-such-pour/non-conformances", headers=headers(admin["token"]), json={"requirement": "x", "kind": "other"}), 404, label="NCR missing pour")
    direct = raise_ncr(client, admin["token"], pour["pour_id"], requirement="Formwork misaligned", kind="workmanship")
    assert direct["pour_id"] == pour["pour_id"] and direct["requirement"] == "Formwork misaligned"

    inspection = raise_inspection(client, admin["token"], pour["pour_id"])
    from_inspection = ok(
        client.post(
            f"/api/inspections/{inspection['inspection_id']}/non-conformances",
            headers=headers(admin["token"]),
            json={"requirement": "Inspection cover defect requires correction", "kind": "inspection"},
        ),
        "NCR from inspection",
    )
    assert from_inspection["pour_id"] == pour["pour_id"] and from_inspection["inspection_id"] == inspection["inspection_id"]
    detail = ok(client.get(f"/api/non-conformances/{from_inspection['ncr_id']}", headers=headers(admin["token"])))
    assert detail["source_inspection_id"] == inspection["inspection_id"]

    decide_inspection(client, admin["token"], inspection["inspection_id"], "passed")
    place_pour(client, admin["token"], pour["pour_id"])
    cy = add_cylinder_set(client, admin["token"], pour["pour_id"], count=1, cast_date="2024-01-01", required=30, ages=[7])
    brk = add_break(client, admin["token"], cy["cylinder_set_id"], 1, 35, "2024-01-08")
    from_break = ok(
        client.post(
            f"/api/cylinder-breaks/{brk['break_id']}/non-conformances",
            headers=headers(admin["token"]),
            json={"requirement": "Cylinder strength below specified requirement", "kind": "strength"},
        ),
        "NCR from break",
    )
    assert from_break["pour_id"] == pour["pour_id"] and from_break["break_id"] == brk["break_id"]
    refused(client.post("/api/inspections/no-such-inspection/non-conformances", headers=headers(admin["token"]), json={"requirement": "x", "kind": "other"}), 404, label="NCR from missing inspection")
    refused(client.post("/api/cylinder-breaks/no-such-break/non-conformances", headers=headers(admin["token"]), json={"requirement": "x", "kind": "other"}), 404, label="NCR from missing break")

    second = open_customer(client, admin["token"])
    refused(
        client.post(
            f"/api/pours/{pour['pour_id']}/non-conformances",
            headers=headers(second["token"]),
            json={"requirement": "Cross tenant", "kind": "other"},
        ),
        404,
        label="NCR on another customer's pour",
    )


def test_r27_ncr_close_out_needs_action_distinct_approver_and_photo_for_strength(client):
    admin = admin_session(client)
    qm = make_user(client, admin["token"], "qm27@example.com", "Quality Manager", "quality_manager", "Quality!Manager2024")
    pour = create_pour(client, admin["token"], reference="P-270")
    ncr = raise_ncr(client, admin["token"], pour["pour_id"], requirement="Cylinder strength below requirement", kind="strength")
    refused(
        client.post(f"/api/non-conformances/{ncr['ncr_id']}/close-out", headers=headers(admin["token"]), json={}),
        422,
        contains="corrective_action",
        label="close-out missing corrective action",
    )
    refused(
        client.post(f"/api/non-conformances/{ncr['ncr_id']}/close-out", headers=headers(qm["token"]), json={"corrective_action": "Core tested and accepted"}),
        409,
        contains="photograph",
        label="strength close-out without photo",
    )
    ok(
        client.post(
            f"/api/non-conformances/{ncr['ncr_id']}/photo",
            headers=headers(admin["token"]),
            files={"photo": ("strength.jpg", b"strength evidence", "image/jpeg")},
        ),
        "upload strength photo",
    )
    refused(
        client.post(
            f"/api/non-conformances/{ncr['ncr_id']}/close-out",
            headers=headers(admin["token"]),
            json={"corrective_action": "Core tested and accepted"},
        ),
        403,
        label="raiser close-out while another eligible approver exists",
    )
    closed = ok(
        client.post(
            f"/api/non-conformances/{ncr['ncr_id']}/close-out",
            headers=headers(qm["token"]),
            json={"corrective_action": "Core tested and accepted"},
        ),
        "QM close-out",
    )
    assert closed["status"] == "closed" and closed["approval_valid"] is True
    assert closed["same_person_decision"] is False
    assert closed["decided_by"] == qm["user_id"]
    history = ok(client.get(f"/api/non-conformances/{ncr['ncr_id']}", headers=headers(admin["token"])))["history"]
    assert any(h["field"] == "same_person_decision" and h["new_value"] == "false" for h in history)

    # Sole-member strength close-out records same_person_decision true where nobody else may decide.
    second = open_customer(client, admin["token"])
    pour2 = create_pour(client, second["token"], reference="P-271")
    ncr2 = raise_ncr(client, second["token"], pour2["pour_id"], requirement="Strength below requirement", kind="strength")
    ok(client.post(f"/api/non-conformances/{ncr2['ncr_id']}/photo", headers=headers(second["token"]), files={"photo": ("s.jpg", b"evidence", "image/jpeg")}), "photo")
    sole = ok(
        client.post(
            f"/api/non-conformances/{ncr2['ncr_id']}/close-out",
            headers=headers(second["token"]),
            json={"corrective_action": "Approved by sole member"},
        ),
        "sole close-out",
    )
    assert sole["same_person_decision"] is True
    history2 = ok(client.get(f"/api/non-conformances/{ncr2['ncr_id']}", headers=headers(second["token"])))["history"]
    assert any(h["field"] == "same_person_decision" and h["new_value"] == "true" for h in history2)


def test_r28_not_a_nonconformance_distinct_person_reason_kept_and_stays_listed(client):
    admin = admin_session(client)
    qm = make_user(client, admin["token"], "qm28@example.com", "Quality Manager", "quality_manager", "Quality!Manager2024")
    pour = create_pour(client, admin["token"], reference="P-280")
    ncr = raise_ncr(client, admin["token"], pour["pour_id"], requirement="Tie wire exposed", kind="workmanship")
    refused(
        client.post(
            f"/api/non-conformances/{ncr['ncr_id']}/not-a-non-conformance",
            headers=headers(admin["token"]),
            json={"reason": "own decision"},
        ),
        403,
        label="raiser decides not a non-conformance while another eligible exists",
    )
    decided = ok(
        client.post(
            f"/api/non-conformances/{ncr['ncr_id']}/not-a-non-conformance",
            headers=headers(qm["token"]),
            json={"reason": "Condition complies with approved detail"},
        ),
        "not a non-conformance",
    )
    assert decided["status"] == "not_a_non_conformance"
    assert decided["reason"] == "Condition complies with approved detail"
    assert decided["decided_by"] == qm["user_id"]
    assert decided["same_person_decision"] is False
    refused(
        client.post(
            f"/api/non-conformances/{ncr['ncr_id']}/not-a-non-conformance",
            headers=headers(qm["token"]),
            json={"reason": "again"},
        ),
        409,
        label="not a NCR twice",
    )
    listed = ok(client.get(f"/api/pours/{pour['pour_id']}/non-conformances", headers=headers(admin["token"])))
    assert listed["total"] == 1
    assert listed["non_conformances"][0]["status"] == "not_a_non_conformance"
    detail = ok(client.get(f"/api/non-conformances/{ncr['ncr_id']}", headers=headers(admin["token"])))
    assert detail["decision_reason"] == "Condition complies with approved detail"


# --------------------------------------------------------------------------------------
# Accounts, roles, separation, take-backs, register, ask, notifications
# --------------------------------------------------------------------------------------


def test_accounts_bootstrap_password_refresh_reset_and_close(client, monkeypatch):
    # Bootstrap is only the deploy-named e-mail, and only once.
    monkeypatch.setenv("PLATFORM_ADMIN_EMAIL", "")
    refused(
        client.post(
            "/api/auth/register-first-admin",
            json={"email": ADMIN_EMAIL, "name": ADMIN_NAME, "password": ADMIN_PASSWORD, "tenant_name": TENANT_NAME},
        ),
        403,
        label="bootstrap with empty platform admin",
    )
    monkeypatch.setenv("PLATFORM_ADMIN_EMAIL", ADMIN_EMAIL)
    refused(
        client.post(
            "/api/auth/register-first-admin",
            json={"email": "other@example.com", "name": "Other", "password": ADMIN_PASSWORD, "tenant_name": TENANT_NAME},
        ),
        403,
        contains="PLATFORM_ADMIN_EMAIL",
        label="bootstrap with another e-mail",
    )
    admin = bootstrap(client)
    refused(
        client.post(
            "/api/auth/register-first-admin",
            json={"email": ADMIN_EMAIL, "name": "Again", "password": ADMIN_PASSWORD, "tenant_name": "Other"},
        ),
        409,
        label="bootstrap twice",
    )
    refused(client.post("/api/auth/sign-in", json={"email": ADMIN_EMAIL, "password": "WrongPassword!2024"}), 401, label="wrong password")
    refused(client.post("/api/auth/sign-in", json={"email": "nobody@example.com", "password": ADMIN_PASSWORD}), 401, label="unknown e-mail")

    session = sign_in(client)
    me = ok(client.get("/api/auth/me", headers=headers(session["access_token"])))
    assert me["user_id"] == admin["user_id"] and me["customer_id"] == admin["customer_id"]
    assert me["email"] == ADMIN_EMAIL and me["role"] == "owner"
    assert session["expires_in"] == 900

    # Refresh tokens work once; a reused one ends the session.
    pair1 = ok(client.post("/api/auth/refresh", json={"refresh_token": session["refresh_token"]}), "refresh one")
    assert pair1["expires_in"] == 900 and pair1["refresh_token"] != session["refresh_token"]
    refused(client.post("/api/auth/refresh", json={"refresh_token": session["refresh_token"]}), 401, label="refresh reuse")
    refused(client.get("/api/auth/me", headers=headers(pair1["access_token"])), 401, label="session ended by reuse")

    # Sign-out ends the current session.
    session2 = sign_in(client)
    ended = ok(client.post("/api/auth/sign-out", headers=headers(session2["access_token"]), json={}), "sign out")
    assert ended["ended"] is True
    refused(client.get("/api/auth/me", headers=headers(session2["access_token"])), 401, label="me after sign out")

    # Password length rules and change password ending other sessions.
    owner_token = sign_in(client)["access_token"]
    refused(
        client.post(
            "/api/users",
            headers=headers(owner_token),
            json={"email": "short@example.com", "name": "Short", "password": "12345678901", "role": "site_engineer"},
        ),
        422,
        contains="password",
        label="password too short",
    )
    refused(
        client.post(
            "/api/users",
            headers=headers(owner_token),
            json={"email": "long@example.com", "name": "Long", "password": "x" * 129, "role": "site_engineer"},
        ),
        422,
        contains="password",
        label="password too long",
    )
    long_but_allowed = "A1!" + ("z" * 97)
    engineer = make_user(client, owner_token, "engineer@example.com", "Site Engineer", "site_engineer", long_but_allowed)
    assert len(long_but_allowed) == 100
    eng_login1 = sign_in(client, engineer["email"], long_but_allowed)
    eng_login2 = sign_in(client, engineer["email"], long_but_allowed)
    refused(
        client.post(
            "/api/auth/change-password",
            headers=headers(eng_login1["access_token"]),
            json={"current_password": "WrongCurrent!2024", "new_password": "NewConcrete!2024"},
        ),
        422,
        contains="current_password",
        label="change password wrong present",
    )
    refused(
        client.post(
            "/api/auth/change-password",
            headers=headers(eng_login1["access_token"]),
            json={"current_password": long_but_allowed, "new_password": "short"},
        ),
        422,
        contains="new_password",
        label="change password too short",
    )
    changed = ok(
        client.post(
            "/api/auth/change-password",
            headers=headers(eng_login1["access_token"]),
            json={"current_password": long_but_allowed, "new_password": "NewConcrete!2024"},
        ),
        "change password",
    )
    assert changed["changed"] is True and changed["other_sessions_ended"] is True
    refused(client.get("/api/auth/me", headers=headers(eng_login2["access_token"])), 401, label="other session ended")
    ok(client.get("/api/auth/me", headers=headers(eng_login1["access_token"])), "current session stays")
    refused(client.post("/api/auth/sign-in", json={"email": engineer["email"], "password": long_but_allowed}), 401, label="old password fails")
    sign_in(client, engineer["email"], "NewConcrete!2024")

    # Forgotten password: same answer for unknown; single-use link delivered to stored address with token in fragment.
    client.smtp.clear()
    unknown_forgot = ok(client.post("/api/auth/forgot-password", json={"email": "missing@example.com"}), "forgot unknown")
    assert unknown_forgot == {"accepted": True}
    forgot = ok(client.post("/api/auth/forgot-password", json={"email": ADMIN_EMAIL}), "forgot admin")
    assert forgot == {"accepted": True}
    assert "token" not in json.dumps(forgot).lower()
    message = client.smtp.wait_for(lambda m: m["subject"] == "Reset your CON101 password" and ADMIN_EMAIL in m["rcpt_tos"])
    assert message is not None, "password reset message was not delivered to the stored address"
    assert "http://con101.test/#reset=" in message["text"]
    match = re.search(r"#reset=([A-Za-z0-9_\-%]+)", message["text"])
    assert match, message["text"]
    token = match.group(1)
    refused(
        client.post("/api/auth/reset-password", json={"token": "made-up-reset-token", "new_password": "ResetConcrete!2024"}),
        422,
        contains="token",
        label="bad reset token sample",
    )
    refused(
        client.post("/api/auth/reset-password", json={"token": token, "new_password": "short"}),
        422,
        contains="new_password",
        label="reset password too short",
    )
    done = ok(client.post("/api/auth/reset-password", json={"token": token, "new_password": "ResetConcrete!2024"}), "reset password")
    assert done == {"changed": True}
    refused(client.post("/api/auth/reset-password", json={"token": token, "new_password": "AnotherConcrete!2024"}), 422, label="reset token reuse")
    refused(client.post("/api/auth/sign-in", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD}), 401, label="old admin password fails")
    owner_token = sign_in(client, ADMIN_EMAIL, "ResetConcrete!2024")["access_token"]

    # Closing an account blocks sign-in and keeps the person's records attributed to them.
    leaves = make_user(client, owner_token, "leaver@example.com", "Leaving Engineer", "site_engineer")
    pour = create_pour(client, leaves["token"], reference="P-LEAVER")
    refused(
        client.post(f"/api/users/{admin['user_id']}/close", headers=headers(owner_token), json={}),
        409,
        label="close last owner",
    )
    closed = ok(client.post(f"/api/users/{leaves['user_id']}/close", headers=headers(owner_token), json={}), "close account")
    assert closed["blocked"] is True
    refused(client.post("/api/auth/sign-in", json={"email": leaves["email"], "password": leaves["password"]}), 401, label="closed account sign-in")
    kept = ok(client.get(f"/api/pours/{pour['pour_id']}", headers=headers(owner_token)))
    assert kept["created_by"] == leaves["user_id"]
    users = ok(client.get("/api/users", headers=headers(owner_token)))
    assert users["total"] >= 3 and any(u["user_id"] == leaves["user_id"] and u["blocked"] for u in users["users"])


def test_roles_customer_separation_and_role_changes(client):
    admin = admin_session(client)
    engineer = make_user(client, admin["token"], "eng@example.com", "Engineer", "site_engineer")
    inspector = make_user(client, admin["token"], "insp@example.com", "Inspector", "inspector")
    qm = make_user(client, admin["token"], "qm@example.com", "Quality Manager", "quality_manager")
    users = ok(client.get("/api/users", headers=headers(admin["token"])))
    assert users["total"] == 4

    # Non-administrators cannot manage users or open customers.
    refused(client.get("/api/users", headers=headers(engineer["token"])), 403, label="engineer list users")
    refused(
        client.post(
            "/api/users",
            headers=headers(inspector["token"]),
            json={"email": "x@example.com", "name": "X", "password": "Valid!Password2024", "role": "inspector"},
        ),
        403,
        label="inspector create user",
    )
    refused(
        client.post(
            "/api/customers",
            headers=headers(qm["token"]),
            json={"name": "Other", "admin_email": "x@example.com", "admin_name": "X", "admin_password": "Valid!Password2024"},
        ),
        403,
        label="non-installation-admin opens customer",
    )

    # Role rights: engineer creates; inspector and quality manager cannot create pours.
    pour = create_pour(client, engineer["token"], reference="P-ROLE")
    refused(
        client.post("/api/pours", headers=headers(inspector["token"]), json={"reference": "P-I", "element": "E", "location": "L", "mix": "M", "planned_date": "2024-01-01"}),
        403,
        label="inspector creates pour",
    )
    refused(client.post("/api/pours", headers=headers(qm["token"]), json={"reference": "P-Q", "element": "E", "location": "L", "mix": "M", "planned_date": "2024-01-01"}), 403, label="QM creates pour")
    inspection = raise_inspection(client, engineer["token"], pour["pour_id"])
    refused(
        client.post(
            f"/api/inspections/{inspection['inspection_id']}/decision",
            headers=headers(engineer["token"]),
            json={"decision": "passed", "reason": "own"},
        ),
        403,
        label="engineer decides inspection",
    )
    decide_inspection(client, inspector["token"], inspection["inspection_id"], "passed")
    refused(client.post(f"/api/pours/{pour['pour_id']}/close", headers=headers(inspector["token"]), json={}), 403, label="inspector closes pour")

    # Role change by owner; last owner cannot be removed.
    promoted = ok(
        client.post(
            f"/api/users/{engineer['user_id']}/role",
            headers=headers(admin["token"]),
            json={"role": "inspector"},
        ),
        "change role",
    )
    assert promoted["role"] == "inspector"
    refused(
        client.post(
            f"/api/users/{admin['user_id']}/role",
            headers=headers(admin["token"]),
            json={"role": "site_engineer"},
        ),
        409,
        label="demote last owner",
    )
    refused(
        client.post(
            f"/api/users/{admin['user_id']}/role",
            headers=headers(admin["token"]),
            json={"role": "wizard"},
        ),
        422,
        contains="role",
        label="unknown role",
    )

    # A second customer sees none of the first customer's records: 404, never 403 and never the record.
    second = open_customer(client, admin["token"])
    created_for_second = ok(client.get(f"/api/pours/{pour['pour_id']}", headers=headers(second["token"])), "should fail") if False else None
    for method, path, body, kwargs in [
        ("GET", f"/api/pours/{pour['pour_id']}", None, {}),
        ("POST", f"/api/pours/{pour['pour_id']}/inspections", {"element": "C2", "stage": "pre"}, {}),
        ("GET", f"/api/inspections/{inspection['inspection_id']}", None, {}),
        ("GET", f"/api/pours/{pour['pour_id']}/temperature-readings", None, {}),
        ("POST", f"/api/pours/{pour['pour_id']}/removal-requests", {"element": "C2", "reason": "x"}, {}),
        ("POST", f"/api/pours/{pour['pour_id']}/non-conformances", {"requirement": "x", "kind": "other"}, {}),
        ("POST", f"/api/pours/{pour['pour_id']}/corrections", {"field": "location", "new_value": "x", "reason": "y"}, {}),
    ]:
        resp = client.request(method, path, headers=headers(second["token"]), json=body)
        refused(resp, 404, label=f"foreign {method} {path}")

    # The customer comes from the session, never from the request body.
    injected = ok(
        client.post(
            "/api/pours",
            headers=headers(admin["token"]),
            json={
                "reference": "P-SESSION",
                "element": "Wall",
                "location": "Level 1",
                "mix": "C25/30",
                "planned_date": "2024-03-01",
                "customer_id": second["customer_id"],
            },
        ),
        "create pour with injected customer",
    )
    assert injected["pour_id"]
    assert ok(client.get(f"/api/pours/{injected['pour_id']}", headers=headers(admin["token"])))["pour_id"] == injected["pour_id"]
    refused(client.get(f"/api/pours/{injected['pour_id']}", headers=headers(second["token"])), 404, label="injected customer ignored")
    second_users = ok(client.get("/api/users", headers=headers(second["token"])))
    assert all(u["customer_id"] == second["customer_id"] for u in second_users["users"])
    refused(
        client.post(f"/api/users/{engineer['user_id']}/close", headers=headers(second["token"]), json={}),
        404,
        label="foreign user close is 404 before role check",
    )


def test_approval_take_backs_block_right_until_new_approval_and_audit_chain(client):
    admin = admin_session(client)
    token = admin["token"]
    # Inspection take-back.
    built = placed_pour(client, token, reference="P-TB1")
    take_insp = ok(
        client.post(
            f"/api/inspections/{built['inspection_id']}/take-back",
            headers=headers(token),
            json={"reason": "Approval taken back after re-check"},
        ),
        "take back inspection",
    )
    assert take_insp["status"] == "open" and take_insp["approval_valid"] is False
    assert take_insp["taken_back_by"] == admin["user_id"] and take_insp["reason"] == "Approval taken back after re-check"
    # The pour stays where it is; another pour cannot use this pass; the same pour cannot take placement work on an invalid pass.
    # A fresh pour whose only pass was taken back cannot be placed.
    fresh = create_pour(client, token, reference="P-TB2")
    insp = raise_inspection(client, token, fresh["pour_id"])
    decide_inspection(client, token, insp["inspection_id"], "passed")
    ok(client.post(f"/api/inspections/{insp['inspection_id']}/take-back", headers=headers(token), json={"reason": "Re-check"}), "take back fresh")
    refused(client.post(f"/api/pours/{fresh['pour_id']}/placement", headers=headers(token), json={"placed_at": PAST_PLACED}), 409, label="placement after take-back")
    decide_inspection(client, token, insp["inspection_id"], "passed", "Second pass")
    ok(client.post(f"/api/pours/{fresh['pour_id']}/placement", headers=headers(token), json={"placed_at": PAST_PLACED}), "placement after new pass")

    # Removal take-back.
    rem_built = curing_pour(client, token, reference="P-TB3")
    removal = ok(
        client.post(f"/api/pours/{rem_built['pour_id']}/removal-requests", headers=headers(token), json={"element": "Column C2", "reason": "Curing complete"}),
        "removal request",
    )
    ok(client.post(f"/api/removal-requests/{removal['removal_id']}/decision", headers=headers(token), json={"decision": "approved", "element": "Column C2", "reason": "approved"}), "approve")
    tb_rem = ok(
        client.post(
            f"/api/removal-requests/{removal['removal_id']}/take-back",
            headers=headers(token),
            json={"reason": "Approval taken back after re-check"},
        ),
        "take back removal",
    )
    assert tb_rem["status"] == "pending" and tb_rem["approval_valid"] is False
    refused(
        client.post(f"/api/removal-requests/{removal['removal_id']}/complete", headers=headers(token), json={"removed_at": PAST_CURING_REMOVED}),
        409,
        label="complete after removal take-back",
    )
    ok(client.post(f"/api/removal-requests/{removal['removal_id']}/decision", headers=headers(token), json={"decision": "approved", "element": "Column C2", "reason": "re-approved"}), "re-approve removal")
    ok(client.post(f"/api/removal-requests/{removal['removal_id']}/complete", headers=headers(token), json={"removed_at": PAST_CURING_REMOVED}), "complete after re-approval")
    refused(
        client.post(f"/api/removal-requests/{removal['removal_id']}/take-back", headers=headers(token), json={"reason": "too late"}),
        409,
        label="take back after done",
    )

    # Close-out take-back.
    close_built = formwork_removed_pour(client, token, reference="P-TB4")
    cy = add_cylinder_set(client, token, close_built["pour_id"], count=1, ages=[7], required=30)
    add_break(client, token, cy["cylinder_set_id"], 1, 35, "2024-01-08")
    ncr = raise_ncr(client, token, close_built["pour_id"], requirement="Face defect", kind="workmanship")
    ok(client.post(f"/api/non-conformances/{ncr['ncr_id']}/close-out", headers=headers(token), json={"corrective_action": "Made good"}), "close out")
    tb_ncr = ok(
        client.post(
            f"/api/non-conformances/{ncr['ncr_id']}/close-out/take-back",
            headers=headers(token),
            json={"reason": "Close-out taken back after re-check"},
        ),
        "take back close-out",
    )
    assert tb_ncr["status"] == "reapproval_required" and tb_ncr["approval_valid"] is False
    refused(client.post(f"/api/pours/{close_built['pour_id']}/close", headers=headers(token), json={}), 409, label="close pour with reapproval_required NCR")
    ok(client.post(f"/api/non-conformances/{ncr['ncr_id']}/close-out", headers=headers(token), json={"corrective_action": "Made good and re-inspected"}), "re-close out")
    ok(client.post(f"/api/pours/{close_built['pour_id']}/close", headers=headers(token), json={}), "close after re-approval")

    from app.integrations import audit_adapter

    proof = audit_adapter.verify_chain(admin["customer_id"])
    assert proof.get("verified") is True, proof
    events = audit_adapter.query(admin["customer_id"], resource_type="inspection")
    assert events.get("status") == "success" and events.get("count", 0) >= 1


def test_my_work_register_filters_reload_and_sign_out(client):
    admin = admin_session(client)
    engineer = make_user(client, admin["token"], "engw@example.com", "Engineer W", "site_engineer")
    inspector = make_user(client, admin["token"], "inspw@example.com", "Inspector W", "inspector")
    qm = make_user(client, admin["token"], "qmw@example.com", "QM W", "quality_manager")

    p1 = create_pour(client, engineer["token"], reference="P-W1", element="Column C2")
    p2 = create_pour(client, engineer["token"], reference="P-W2", element="Wall W9")
    p3 = create_pour(client, engineer["token"], reference="P-W3", element="Beam B1")
    ok(client.post(f"/api/pours/{p3['pour_id']}/call-off", headers=headers(admin["token"]), json={"reason": "Site closed"}), "call off")
    i1 = raise_inspection(client, engineer["token"], p1["pour_id"], element="Column C2", stage="pre")
    decide_inspection(client, inspector["token"], i1["inspection_id"], "passed", "ok")
    place_pour(client, engineer["token"], p1["pour_id"])
    cy = add_cylinder_set(client, engineer["token"], p1["pour_id"], count=1, ages=[7], required=30)
    i2 = raise_inspection(client, engineer["token"], p2["pour_id"], element="Wall W9", stage="pre")
    ncr = raise_ncr(client, engineer["token"], p1["pour_id"], requirement="Open workmanship item", kind="workmanship")

    # Owner sees every register of the customer in every state.
    owner_work = ok(client.get("/api/my-work", headers=headers(admin["token"])))
    assert owner_work["role"] == "owner"
    assert {p["reference"] for p in owner_work["pours"]} == {"P-W1", "P-W2", "P-W3"}
    assert any(p["stage"] == "called_off" for p in owner_work["pours"])
    assert len(owner_work["inspections"]) == 2
    assert len(owner_work["cylinder_sets"]) == 1
    assert len(owner_work["non_conformances"]) == 1

    # Engineer sees their own pours, requests and cylinder sets.
    eng_work = ok(client.get("/api/my-work", headers=headers(engineer["token"])))
    assert eng_work["role"] == "site_engineer"
    assert {p["reference"] for p in eng_work["pours"]} == {"P-W1", "P-W2", "P-W3"}
    assert {i["inspection_id"] for i in eng_work["inspections"]} == {i1["inspection_id"], i2["inspection_id"]}
    assert len(eng_work["cylinder_sets"]) == 1

    # Inspector sees requests waiting on decision (the open one).
    insp_work = ok(client.get("/api/my-work", headers=headers(inspector["token"])))
    assert insp_work["role"] == "inspector"
    assert [i["inspection_id"] for i in insp_work["inspections"]] == [i2["inspection_id"]]
    assert insp_work["pours"] == []

    # Quality manager sees non-conformances awaiting close-out.
    qm_work = ok(client.get("/api/my-work", headers=headers(qm["token"])))
    assert qm_work["role"] == "quality_manager"
    assert [n["ncr_id"] for n in qm_work["non_conformances"]] == [ncr["ncr_id"]]

    # Filters and paging read through the same register.
    by_ref = ok(client.get("/api/pours", headers=headers(admin["token"]), params={"reference": "P-W1"}))
    assert by_ref["total"] == 1 and by_ref["pours"][0]["pour_id"] == p1["pour_id"]
    by_element = ok(client.get("/api/pours", headers=headers(admin["token"]), params={"element": "Column C2"}))
    assert by_element["total"] == 1
    by_state = ok(client.get("/api/pours", headers=headers(admin["token"]), params={"state": "called_off"}))
    assert by_state["total"] == 1 and by_state["pours"][0]["pour_id"] == p3["pour_id"]
    by_date = ok(client.get("/api/pours", headers=headers(admin["token"]), params={"date_from": "2024-01-01", "date_to": "2024-12-31"}))
    assert by_date["total"] == 3
    page1 = ok(client.get("/api/pours", headers=headers(admin["token"]), params={"limit": 2, "offset": 0}))
    page2 = ok(client.get("/api/pours", headers=headers(admin["token"]), params={"limit": 2, "offset": 2}))
    assert page1["total"] == 3 and len(page1["pours"]) == 2 and len(page2["pours"]) == 1
    assert {p["pour_id"] for p in page1["pours"]} | {p["pour_id"] for p in page2["pours"]} == {p1["pour_id"], p2["pour_id"], p3["pour_id"]}
    open_insp = ok(client.get("/api/inspections", headers=headers(admin["token"]), params={"status": "open"}))
    assert open_insp["total"] == 1 and open_insp["inspections"][0]["inspection_id"] == i2["inspection_id"]
    date_insp = ok(client.get("/api/inspections", headers=headers(admin["token"]), params={"date_from": "2024-01-01", "date_to": "2099-12-31"}))
    assert date_insp["total"] == 2
    future_insp = ok(client.get("/api/inspections", headers=headers(admin["token"]), params={"date_from": "2099-01-01"}))
    assert future_insp["total"] == 0

    # A closed pour is shown as closed after reload in the owner's register (second customer, sole owner).
    second = open_customer(client, admin["token"])
    closed = closed_pour(client, second["token"], reference="P-W-CLOSED")
    again = ok(client.get("/api/my-work", headers=headers(second["token"])))
    assert any(p["pour_id"] == closed["pour_id"] and p["stage"] == "closed" for p in again["pours"])

    # Signing out ends the session and clears that person's access.
    eng_session = sign_in(client, engineer["email"], engineer["password"])
    ok(client.post("/api/auth/sign-out", headers=headers(eng_session["access_token"]), json={}), "sign out engineer")
    refused(client.get("/api/my-work", headers=headers(eng_session["access_token"])), 401, label="my-work after sign out")


def test_ask_con101_records_citations_formulas_no_answer_and_isolation(client, monkeypatch):
    admin = admin_session(client)
    token = admin["token"]
    pour = placed_pour(client, token, reference="P-ASK")
    ok(client.post(f"/api/pours/{pour['pour_id']}/temperature-readings", headers=headers(token), json={"taken_at": "2024-01-02T09:00:00+00:00", "point": "North face", "concrete_temp_c": 18, "ambient_temp_c": 10}), "r1")
    ok(client.post(f"/api/pours/{pour['pour_id']}/temperature-readings", headers=headers(token), json={"taken_at": "2024-01-02T10:00:00+00:00", "point": "South face", "concrete_temp_c": 22, "ambient_temp_c": 12}), "r2")
    cy = add_cylinder_set(client, token, pour["pour_id"], count=1, cast_date="2024-01-01", required=30, ages=[7])
    add_break(client, token, cy["cylinder_set_id"], 1, 35, "2024-01-08")
    removal = ok(client.post(f"/api/pours/{pour['pour_id']}/removal-requests", headers=headers(token), json={"element": "Column C2", "reason": "Curing complete"}), "removal")
    ncr = raise_ncr(client, token, pour["pour_id"], requirement="Honeycomb at face", kind="workmanship")
    second = open_customer(client, admin["token"])
    secret_pour = create_pour(client, second["token"], reference="P-SECRET", element="Secret Wall")

    from app.integrations import chat_adapter

    called = []
    original = chat_adapter.phrase

    def spy(question, rows, fallback):
        called.append((question, list(rows or [])))
        return original(question, rows, fallback)

    monkeypatch.setattr(chat_adapter, "phrase", spy)

    pours_answer = ok(client.post("/api/ask", headers=headers(token), json={"question": "What pours are recorded for this customer?"}), "ask pours")
    assert "P-ASK" in pours_answer["answer"]
    assert any(c.get("record_id") == pour["pour_id"] and c.get("pour_reference") == "P-ASK" for c in pours_answer["citations"])
    assert "P-SECRET" not in json.dumps(pours_answer)

    inspections_answer = ok(client.post("/api/ask", headers=headers(token), json={"question": "Show inspection requests for pour P-ASK"}), "ask inspections")
    assert "P-ASK" in inspections_answer["answer"] and "passed" in inspections_answer["answer"].lower()
    assert inspections_answer["citations"]

    readings_answer = ok(client.post("/api/ask", headers=headers(token), json={"question": "What temperature readings are recorded for pour P-ASK?"}), "ask readings")
    assert "18" in readings_answer["answer"] and "22" in readings_answer["answer"] and readings_answer["citations"]

    avg_answer = ok(client.post("/api/ask", headers=headers(token), json={"question": "What is the average concrete temperature for pour P-ASK?"}), "ask average")
    assert "20.00" in avg_answer["answer"] and "P-ASK" in avg_answer["answer"]
    assert avg_answer["citations"]

    days_answer = ok(client.post("/api/ask", headers=headers(token), json={"question": "How many days between casting and a break for pour P-ASK?"}), "ask cast-break days")
    assert "7" in days_answer["answer"] and "P-ASK" in days_answer["answer"] and days_answer["citations"]

    ncr_answer = ok(client.post("/api/ask", headers=headers(token), json={"question": "What non-conformances are recorded for pour P-ASK?"}), "ask NCR")
    assert "Honeycomb" in ncr_answer["answer"] and ncr_answer["citations"]

    removal_answer = ok(client.post("/api/ask", headers=headers(token), json={"question": "Show formwork removal requests for pour P-ASK"}), "ask removal")
    assert "Curing complete" in removal_answer["answer"]

    assert "50" in ok(client.post("/api/ask", headers=headers(token), json={"question": "What is 12.5 * 4?"}), "ask arithmetic")["answer"]
    assert "0.1" in ok(client.post("/api/ask", headers=headers(token), json={"question": "Convert 100 mm to m"}), "ask unit")["answer"]
    assert "7" in ok(client.post("/api/ask", headers=headers(token), json={"question": "How many days between 2024-01-01 and 2024-01-08?"}), "ask date")["answer"]

    called.clear()
    missing = ok(client.post("/api/ask", headers=headers(token), json={"question": "Show records for pour P-NOPE"}), "ask missing")
    assert missing["answer"].startswith("I do not know")
    assert missing["citations"] == [] and missing["suggestions"]
    assert called == [], "the model must not be called when no row matches"

    called.clear()
    cross = ok(client.post("/api/ask", headers=headers(token), json={"question": "Show the pour P-SECRET"}), "ask foreign")
    assert cross["answer"].startswith("I do not know")
    assert "P-SECRET" not in cross["answer"] and cross["citations"] == []
    assert called == []

    avg_missing = ok(client.post("/api/ask", headers=headers(token), json={"question": "What is the average concrete temperature for pour P-NOPE?"}), "ask average missing")
    assert avg_missing["answer"].startswith("I do not know") and avg_missing["suggestions"]


def test_notifications_admin_delivery_retry_preferences_and_metadata(client, monkeypatch):
    admin = admin_session(client)
    engineer = make_user(client, admin["token"], "notify@example.com", "Notify Engineer", "site_engineer")
    client.smtp.clear()

    notice = ok(
        client.post(
            "/api/notifications/notify",
            headers=headers(admin["token"]),
            json={
                "recipient_id": engineer["user_id"],
                "kind": "admin_message",
                "subject": "CON101 notice",
                "message": "Please review the open inspection requests for today.",
                "to": "attacker@example.com",
            },
        ),
        "admin notice",
    )
    assert notice["recipient_id"] == engineer["user_id"] and notice["channel"] == "smtp"
    delivered = client.smtp.wait_for(lambda m: "CON101 notice" in m["subject"] and "notify@example.com" in m["rcpt_tos"])
    assert delivered is not None, "admin notice was not delivered to the stored recipient address"
    assert "attacker@example.com" not in delivered["rcpt_tos"]
    assert "Please review the open inspection requests" in delivered["text"]

    mine = ok(client.get("/api/notifications", headers=headers(engineer["token"])))
    assert any(n["notice_id"] == notice["notice_id"] and not n["read"] for n in mine["notices"])
    assert mine["unread_count"] >= 1
    admin_notices = ok(client.get("/api/notifications", headers=headers(admin["token"])))
    assert all(n["notice_id"] != notice["notice_id"] for n in admin_notices["notices"])

    # Switching the channel off means the next notice stands in the list but is not sent on that channel.
    pref_off = ok(
        client.post("/api/notifications/preferences", headers=headers(engineer["token"]), json={"channel": "smtp", "enabled": False}),
        "preferences off",
    )
    assert pref_off["channel"] == "smtp" and pref_off["enabled"] is False
    refused(
        client.post("/api/notifications/preferences", headers=headers(engineer["token"]), json={"channel": "carrier-pigeon", "enabled": True}),
        422,
        contains="channel",
        label="unknown channel",
    )
    client.smtp.clear()
    ok(
        client.post(
            "/api/notifications/notify",
            headers=headers(admin["token"]),
            json={"recipient_id": engineer["user_id"], "kind": "admin_message", "subject": "When off", "message": "Should not be sent on smtp."},
        ),
        "notice while smtp off",
    )
    time.sleep(0.3)
    assert client.smtp.wait_for(lambda m: "When off" in m["subject"], timeout=0.5) is None

    ok(client.post("/api/notifications/preferences", headers=headers(engineer["token"]), json={"channel": "smtp", "enabled": True}), "preferences on")

    # A refusing provider leaves the notice open; send-open retries it once and never sends twice.
    saved_url = os.environ.get("SMTP_URL")
    saved_port = os.environ.get("SMTP_PORT")
    dead_port = smtp_port = None
    import socket as _socket

    s = _socket.socket()
    s.bind(("127.0.0.1", 0))
    dead_port = s.getsockname()[1]
    s.close()
    monkeypatch.setenv("SMTP_URL", f"smtp://con101:secret@127.0.0.1:{dead_port}?from=no-reply%40con101.test")
    monkeypatch.setenv("SMTP_PORT", str(dead_port))
    client.smtp.clear()
    failed_notice = ok(
        client.post(
            "/api/notifications/notify",
            headers=headers(admin["token"]),
            json={"recipient_id": engineer["user_id"], "kind": "admin_message", "subject": "Retry me", "message": "This message waits for the provider."},
        ),
        "notice during provider outage",
    )
    time.sleep(0.3)
    assert client.smtp.wait_for(lambda m: "Retry me" in m["subject"], timeout=0.5) is None
    monkeypatch.setenv("SMTP_URL", saved_url)
    monkeypatch.setenv("SMTP_PORT", saved_port)
    retried = ok(client.post("/api/notifications/send-open", headers=headers(engineer["token"]), json={}), "send-open")
    assert retried["sent"] >= 1 and retried["open"] == 0
    got = client.smtp.wait_for(lambda m: "Retry me" in m["subject"] and "notify@example.com" in m["rcpt_tos"])
    assert got is not None, "send-open did not retry the open notice"
    again = ok(client.post("/api/notifications/send-open", headers=headers(engineer["token"]), json={}), "send-open again")
    time.sleep(0.2)
    assert len([m for m in client.smtp.messages if "Retry me" in m["subject"]]) == 1
    notices = ok(client.get("/api/notifications", headers=headers(engineer["token"])))
    state_row = next(n for n in notices["notices"] if n["notice_id"] == failed_notice["notice_id"])
    assert state_row["state"] == "sent" and state_row["sent_at"]


def test_event_notifications_observed_for_refusal_waiting_break_and_ncr(client):
    admin = admin_session(client)
    engineer = make_user(client, admin["token"], "site@example.com", "Site Engineer", "site_engineer")
    inspector = make_user(client, admin["token"], "quality@example.com", "Inspector", "inspector")
    qm = make_user(client, admin["token"], "manager@example.com", "Quality Manager", "quality_manager")
    client.smtp.clear()

    pour = create_pour(client, engineer["token"], reference="P-EVT")
    inspection = raise_inspection(client, engineer["token"], pour["pour_id"])
    decide_inspection(client, inspector["token"], inspection["inspection_id"], "refused", "Cover too low")
    refusal_mail = client.smtp.wait_for(lambda m: m["subject"] == "Inspection request refused" and "site@example.com" in m["rcpt_tos"])
    assert refusal_mail is not None, "inspection refusal notice was not observed"
    assert "P-EVT" in refusal_mail["text"] and "Cover too low" in refusal_mail["text"]
    assert "http://" not in refusal_mail["text"].split("-- envelope --")[0]

    second_inspection = raise_inspection(client, engineer["token"], pour["pour_id"])
    decide_inspection(client, inspector["token"], second_inspection["inspection_id"], "passed")
    place_pour(client, engineer["token"], pour["pour_id"])
    removal = ok(
        client.post(
            f"/api/pours/{pour['pour_id']}/removal-requests",
            headers=headers(engineer["token"]),
            json={"element": "Column C2", "reason": "Curing complete"},
        ),
        "removal request",
    )
    waiting_mail = client.smtp.wait_for(lambda m: m["subject"] == "Formwork removal request waiting" and "manager@example.com" in m["rcpt_tos"])
    assert waiting_mail is not None, "removal waiting notice was not observed by the approver"
    assert "Column C2" in waiting_mail["text"] and "P-EVT" in waiting_mail["text"]

    cy = add_cylinder_set(client, engineer["token"], pour["pour_id"], count=1, cast_date="2024-01-01", required=30, ages=[7])
    add_break(client, engineer["token"], cy["cylinder_set_id"], 1, 20, "2024-01-08")
    below_mail = client.smtp.wait_for(lambda m: m["subject"] == "Cylinder break below required strength" and "manager@example.com" in m["rcpt_tos"])
    assert below_mail is not None, "below-strength notice was not observed"

    ncr = raise_ncr(client, engineer["token"], pour["pour_id"], requirement="Honeycombing at face", kind="workmanship")
    raised_mail = client.smtp.wait_for(lambda m: m["subject"] == "Non-conformance raised" and "manager@example.com" in m["rcpt_tos"])
    assert raised_mail is not None, "NCR raised notice was not observed"
    assert "Honeycombing at face" in raised_mail["text"]

    ok(
        client.post(
            f"/api/non-conformances/{ncr['ncr_id']}/close-out",
            headers=headers(qm["token"]),
            json={"corrective_action": "Honeycombing removed and face made good"},
        ),
        "QM close-out",
    )
    closed_mail = client.smtp.wait_for(lambda m: m["subject"] == "Non-conformance closed" and "site@example.com" in m["rcpt_tos"])
    assert closed_mail is not None, "NCR closed notice was not observed by the raiser"
    assert not any(m["subject"] == "Non-conformance closed" and "manager@example.com" in m["rcpt_tos"] for m in client.smtp.messages)


# --------------------------------------------------------------------------------------
# Locked/unlocked corrections, deletion, concrete requirements, blocks and sample chain
# --------------------------------------------------------------------------------------


def test_corrections_unlocked_locked_roles_same_value_and_audit(client):
    admin = admin_session(client)
    engineer = make_user(client, admin["token"], "corr-eng@example.com", "Correction Engineer", "site_engineer")
    qm = make_user(client, admin["token"], "corr-qm@example.com", "Correction QM", "quality_manager")
    inspector = make_user(client, admin["token"], "corr-insp@example.com", "Correction Inspector", "inspector")

    # Build a closed pour with distinct deciders so every approval is valid.
    pour = create_pour(client, engineer["token"], reference="P-LOCK", location="Level 1 grid B3")
    inspection = raise_inspection(client, engineer["token"], pour["pour_id"])
    decide_inspection(client, qm["token"], inspection["inspection_id"], "passed", "QM passed")
    place_pour(client, engineer["token"], pour["pour_id"])
    ok(client.post(f"/api/pours/{pour['pour_id']}/temperature-readings", headers=headers(engineer["token"]), json={"taken_at": "2024-01-02T09:00:00+00:00", "point": "North face", "concrete_temp_c": 18.5, "ambient_temp_c": 12.0}), "reading")
    cure_pour(client, engineer["token"], pour["pour_id"])
    removal = ok(client.post(f"/api/pours/{pour['pour_id']}/removal-requests", headers=headers(engineer["token"]), json={"element": "Column C2", "reason": "Curing complete"}), "removal")
    ok(client.post(f"/api/removal-requests/{removal['removal_id']}/decision", headers=headers(qm["token"]), json={"decision": "approved", "element": "Column C2", "reason": "Approved by QM"}), "removal approve")
    ok(client.post(f"/api/removal-requests/{removal['removal_id']}/complete", headers=headers(engineer["token"]), json={"removed_at": PAST_CURING_REMOVED}), "removal complete")
    cy = add_cylinder_set(client, engineer["token"], pour["pour_id"], count=1, cast_date="2024-01-01", required=30, ages=[7])
    ok(client.post(f"/api/cylinder-sets/{cy['cylinder_set_id']}/not-tested", headers=headers(engineer["token"]), json={"cylinder_number": 1, "reason": "Cylinder damaged in transit"}), "not tested")
    ok(client.post(f"/api/pours/{pour['pour_id']}/close", headers=headers(engineer["token"]), json={}), "close pour")
    assert ok(client.get(f"/api/pours/{pour['pour_id']}", headers=headers(engineer["token"])))["stage"] == "closed"

    # Locked pour: site engineer may not correct; the refusal names owner and quality_manager.
    refused(
        client.post(
            f"/api/pours/{pour['pour_id']}/corrections",
            headers=headers(engineer["token"]),
            json={"field": "location", "new_value": "Level 1 grid B4", "reason": "Corrected grid reference"},
        ),
        403,
        contains="quality_manager",
        label="locked pour correction by site engineer",
    )
    assert ok(client.get(f"/api/pours/{pour['pour_id']}", headers=headers(engineer["token"])))["location"] == "Level 1 grid B3"
    allowed = ok(
        client.post(
            f"/api/pours/{pour['pour_id']}/corrections",
            headers=headers(qm["token"]),
            json={"field": "location", "new_value": "Level 1 grid B4", "reason": "Corrected grid reference"},
        ),
        "locked pour correction by QM",
    )
    assert allowed["old_value"] == "Level 1 grid B3" and allowed["new_value"] == "Level 1 grid B4"
    refused(
        client.post(
            f"/api/pours/{pour['pour_id']}/corrections",
            headers=headers(qm["token"]),
            json={"field": "location", "new_value": "Level 1 grid B4", "reason": "Same value again"},
        ),
        422,
        contains="new_value",
        label="same value is not a correction",
    )

    # Locked reading correction: only owner/QM; old value kept.
    readings = ok(client.get(f"/api/pours/{pour['pour_id']}/temperature-readings", headers=headers(engineer["token"])))
    reading_id = readings["readings"][0]["reading_id"]
    refused(
        client.post(
            f"/api/temperature-readings/{reading_id}/corrections",
            headers=headers(engineer["token"]),
            json={"field": "concrete_temp_c", "new_value": "19.0", "reason": "Thermometer re-read"},
        ),
        403,
        contains="quality_manager",
        label="locked reading correction by site engineer",
    )
    fixed_reading = ok(
        client.post(
            f"/api/temperature-readings/{reading_id}/corrections",
            headers=headers(qm["token"]),
            json={"field": "concrete_temp_c", "new_value": "19.0", "reason": "Thermometer re-read"},
        ),
        "locked reading correction by QM",
    )
    assert fixed_reading["old_value"] == "18.5" and fixed_reading["new_value"] == "19"
    readings_after = ok(client.get(f"/api/pours/{pour['pour_id']}/temperature-readings", headers=headers(engineer["token"])))
    assert readings_after["readings"][0]["concrete_temp_c"] == 19.0

    # Locked cylinder not_tested_reason correction keeps old reason in history.
    refused(
        client.post(
            f"/api/cylinder-sets/{cy['cylinder_set_id']}/corrections",
            headers=headers(engineer["token"]),
            json={"field": "not_tested_reason", "new_value": "Cylinder crushed on site", "reason": "Clarified", "cylinder_number": 1},
        ),
        403,
        contains="quality_manager",
        label="locked not-tested reason by site engineer",
    )
    fixed_reason = ok(
        client.post(
            f"/api/cylinder-sets/{cy['cylinder_set_id']}/corrections",
            headers=headers(qm["token"]),
            json={"field": "not_tested_reason", "new_value": "Cylinder crushed on site", "reason": "Clarified", "cylinder_number": 1},
        ),
        "locked not-tested reason by QM",
    )
    assert fixed_reason["old_value"] == "Cylinder damaged in transit" and fixed_reason["new_value"] == "Cylinder crushed on site"
    set_detail = ok(client.get(f"/api/cylinder-sets/{cy['cylinder_set_id']}", headers=headers(qm["token"])))
    assert set_detail["cylinders"][0]["not_tested_reason"] == "Cylinder crushed on site"
    assert any(h["field"] == "not_tested_reason" and h["old_value"] == "Cylinder damaged in transit" for h in set_detail["history"])

    # Called-off pour is locked too; the call-off reason is whitelisted for owner/QM.
    called = create_pour(client, engineer["token"], reference="P-CALLED")
    ok(client.post(f"/api/pours/{called['pour_id']}/call-off", headers=headers(engineer["token"]), json={"reason": "Rain"}), "call off")
    refused(
        client.post(
            f"/api/pours/{called['pour_id']}/corrections",
            headers=headers(engineer["token"]),
            json={"field": "called_off_reason", "new_value": "Heavy rain", "reason": "Clarified reason"},
        ),
        403,
        contains="quality_manager",
        label="locked call-off reason by site engineer",
    )
    fixed_call = ok(
        client.post(
            f"/api/pours/{called['pour_id']}/corrections",
            headers=headers(qm["token"]),
            json={"field": "called_off_reason", "new_value": "Heavy rain", "reason": "Clarified reason"},
        ),
        "locked called-off reason by QM",
    )
    assert fixed_call["old_value"] == "Rain" and fixed_call["new_value"] == "Heavy rain"

    # Unlocked corrections: owner/QM, the enterer, or a role that may create that record type.
    open_pour = create_pour(client, engineer["token"], reference="P-OPEN-C")
    refused(
        client.post(
            f"/api/pours/{open_pour['pour_id']}/corrections",
            headers=headers(inspector["token"]),
            json={"field": "element", "new_value": "Wall W2", "reason": "Wrong element"},
        ),
        403,
        label="inspector cannot correct unlocked pour",
    )
    ok(
        client.post(
            f"/api/pours/{open_pour['pour_id']}/corrections",
            headers=headers(qm["token"]),
            json={"field": "element", "new_value": "Wall W2", "reason": "Wrong element"},
        ),
        "QM unlocked pour correction",
    )
    ok(
        client.post(
            f"/api/pours/{open_pour['pour_id']}/corrections",
            headers=headers(engineer["token"]),
            json={"field": "location", "new_value": "Level 2 grid A1", "reason": "Corrected location"},
        ),
        "site engineer unlocked pour correction",
    )

    from app.integrations import audit_adapter

    proof = audit_adapter.verify_chain(admin["customer_id"])
    assert proof.get("verified") is True, proof
    locked_events = audit_adapter.query(admin["customer_id"], action_name="correction.locked")
    assert locked_events.get("status") == "success" and locked_events.get("count", 0) >= 3


def test_delete_childless_pour_and_children_block(client):
    admin = admin_session(client)
    token = admin["token"]
    childless = create_pour(client, token, reference="P-DEL1")
    removed = ok(client.delete(f"/api/pours/{childless['pour_id']}", headers=headers(token)), "delete childless pour")
    assert removed == {"pour_id": childless["pour_id"], "deleted": True}
    refused(client.get(f"/api/pours/{childless['pour_id']}", headers=headers(token)), 404, label="deleted pour gone")

    with_inspection = create_pour(client, token, reference="P-DEL2")
    inspection = raise_inspection(client, token, with_inspection["pour_id"])
    refused(client.delete(f"/api/pours/{with_inspection['pour_id']}", headers=headers(token)), 409, label="delete pour with inspection")
    assert ok(client.get(f"/api/inspections/{inspection['inspection_id']}", headers=headers(token)))["inspection_id"] == inspection["inspection_id"]

    with_removal = placed_pour(client, token, reference="P-DEL3")
    removal = ok(client.post(f"/api/pours/{with_removal['pour_id']}/removal-requests", headers=headers(token), json={"element": "Column C2", "reason": "Pending"}), "removal")
    refused(client.delete(f"/api/pours/{with_removal['pour_id']}", headers=headers(token)), 409, label="delete pour with removal request")
    assert ok(client.get(f"/api/removal-requests/{removal['removal_id']}", headers=headers(token)))["removal_id"] == removal["removal_id"]


# --------------------------------------------------------------------------------------
# Concrete product requirements M1-M29 and open-point P1-P7
# --------------------------------------------------------------------------------------


def test_m1_every_protected_route_requires_signin(client):
    protected = [
        ("POST", "/api/auth/sign-out", {}),
        ("POST", "/api/auth/change-password", {"current_password": "x", "new_password": "y"}),
        ("GET", "/api/auth/me", None),
        ("POST", "/api/users", {"email": "a@b.com", "name": "A", "password": "x", "role": "inspector"}),
        ("GET", "/api/users", None),
        ("POST", "/api/users/u1/role", {"role": "inspector"}),
        ("POST", "/api/users/u1/close", {}),
        ("POST", "/api/customers", {"name": "N", "admin_email": "a@b.com", "admin_name": "A", "admin_password": "x"}),
        ("POST", "/api/pours", {"reference": "P", "element": "E", "location": "L", "mix": "M", "planned_date": "2024-01-01"}),
        ("GET", "/api/pours", None),
        ("GET", "/api/pours/p1", None),
        ("POST", "/api/pours/p1/placement", {"placed_at": "2024-01-02T08:00:00+00:00"}),
        ("POST", "/api/pours/p1/curing", {}),
        ("POST", "/api/pours/p1/call-off", {"reason": "x"}),
        ("POST", "/api/pours/p1/close", {}),
        ("DELETE", "/api/pours/p1", None),
        ("POST", "/api/pours/p1/corrections", {"field": "location", "new_value": "x", "reason": "y"}),
        ("POST", "/api/pours/p1/inspections", {"element": "E", "stage": "pre"}),
        ("GET", "/api/inspections", None),
        ("GET", "/api/inspections/i1", None),
        ("POST", "/api/inspections/i1/decision", {"decision": "passed", "reason": "x"}),
        ("POST", "/api/inspections/i1/take-back", {"reason": "x"}),
        ("POST", "/api/inspections/i1/corrections", {"field": "element", "new_value": "E", "reason": "y"}),
        ("POST", "/api/pours/p1/temperature-readings", {"taken_at": "2024-01-02T09:00:00+00:00", "point": "N", "concrete_temp_c": 18, "ambient_temp_c": 12}),
        ("GET", "/api/pours/p1/temperature-readings", None),
        ("POST", "/api/temperature-readings/r1/corrections", {"field": "point", "new_value": "N", "reason": "y"}),
        ("POST", "/api/pours/p1/removal-requests", {"element": "E", "reason": "x"}),
        ("GET", "/api/pours/p1/removal-requests", None),
        ("GET", "/api/removal-requests/r1", None),
        ("POST", "/api/removal-requests/r1/decision", {"decision": "approved", "reason": "x", "element": "E"}),
        ("POST", "/api/removal-requests/r1/take-back", {"reason": "x"}),
        ("POST", "/api/removal-requests/r1/complete", {"removed_at": "2024-01-04T10:00:00+00:00"}),
        ("POST", "/api/removal-requests/r1/corrections", {"field": "reason", "new_value": "x", "reason": "y"}),
        ("POST", "/api/pours/p1/cylinder-sets", {"cylinder_count": 1, "cast_date": "2024-01-01", "required_strength_mpa": 30, "break_ages_days": [7]}),
        ("GET", "/api/pours/p1/cylinder-sets", None),
        ("GET", "/api/cylinder-sets/s1", None),
        ("POST", "/api/cylinder-sets/s1/breaks", {"cylinder_number": 1, "strength_mpa": 30, "break_date": "2024-01-08"}),
        ("POST", "/api/cylinder-sets/s1/not-tested", {"cylinder_number": 1, "reason": "x"}),
        ("POST", "/api/cylinder-sets/s1/corrections", {"field": "cylinder_count", "new_value": "2", "reason": "y"}),
        ("POST", "/api/cylinder-breaks/b1/corrections", {"field": "strength_mpa", "new_value": "31", "reason": "y"}),
        ("POST", "/api/pours/p1/non-conformances", {"requirement": "x", "kind": "other"}),
        ("GET", "/api/pours/p1/non-conformances", None),
        ("POST", "/api/inspections/i1/non-conformances", {"requirement": "x", "kind": "other"}),
        ("POST", "/api/cylinder-breaks/b1/non-conformances", {"requirement": "x", "kind": "other"}),
        ("GET", "/api/non-conformances/n1", None),
        ("GET", "/api/non-conformances/n1/photo", None),
        ("POST", "/api/non-conformances/n1/close-out", {"corrective_action": "x"}),
        ("POST", "/api/non-conformances/n1/close-out/take-back", {"reason": "x"}),
        ("POST", "/api/non-conformances/n1/not-a-non-conformance", {"reason": "x"}),
        ("POST", "/api/non-conformances/n1/corrections", {"field": "requirement", "new_value": "x", "reason": "y"}),
        ("POST", "/api/notifications/notify", {"recipient_id": "u1", "kind": "admin_message", "subject": "s", "message": "m"}),
        ("GET", "/api/notifications", None),
        ("POST", "/api/notifications/send-open", {}),
        ("POST", "/api/notifications/preferences", {"channel": "smtp", "enabled": True}),
        ("GET", "/api/my-work", None),
        ("POST", "/api/ask", {"question": "What pours are recorded?"}),
    ]
    for method, path, body in protected:
        response = client.request(method, path, json=body)
        assert response.status_code == 401, f"{method} {path} without sign-in returned {response.status_code}: {response.text}"
    upload = client.post(
        "/api/non-conformances/n1/photo",
        files={"photo": ("a.jpg", b"bytes", "image/jpeg")},
    )
    assert upload.status_code == 401, upload.text


def test_m2_page_and_controls_served(client):
    page = client.get("/")
    assert page.status_code == 200
    assert "text/html" in page.headers.get("content-type", "")
    html = page.text
    assert html.strip() and "CON101" in html
    script = client.get("/static/app.js")
    assert script.status_code == 200 and "location.hash" in script.text
    styles = client.get("/static/styles.css")
    assert styles.status_code == 200 and "@media" in styles.text and "overflow-x: hidden" in styles.text
    combined = html + script.text
    for label in [
        "Sign in", "Sign out", "Change password", "Forgot password", "Reset password",
        "First administrator setup", "My work", "Open pour", "Raise inspection", "Record reading",
        "Request removal", "Cast cylinder set", "Raise non-conformance", "Upload photo", "View photo",
        "Close out non-conformance", "Take back close-out", "Not a non-conformance", "Correction",
        "Send notice", "Save notification preferences", "Retry open notices", "Create user",
        "Change role", "Close account", "Open customer", "Ask CON101", "Ask", "Citations",
    ]:
        assert label.lower() in combined.lower(), f"page control missing: {label}"


def test_m3_health_probes_current_store_and_settings_are_lazy(client, tmp_path, monkeypatch):
    healthy = client.get("/api/health")
    assert healthy.status_code == 200 and healthy.json() == {"status": "healthy", "database": True}

    # A fresh DATA_DIR is picked up on the next call, and a fresh store holds nobody.
    admin = admin_session(client)
    fresh_dir = tmp_path / "fresh-data"
    fresh_dir.mkdir()
    monkeypatch.setenv("DATA_DIR", str(fresh_dir))
    assert client.get("/api/health").status_code == 200
    refused(client.get("/api/auth/me", headers=headers(admin["token"])), 401, label="old store token not valid in fresh store")

    # A DATA_DIR that cannot be reached answers unhealthy with 503, never 500.
    bad = tmp_path / "not-a-folder"
    bad.write_text("file blocks folder creation", encoding="utf-8")
    monkeypatch.setenv("DATA_DIR", str(bad))
    unavailable = client.get("/api/health")
    assert unavailable.status_code == 503
    assert unavailable.json() == {"status": "unhealthy", "database": False}


def test_m4_auth_secret_env_only_and_tokens_end_when_changed(client, monkeypatch):
    admin = admin_session(client)
    assert client.get("/api/auth/me", headers=headers(admin["token"])).status_code == 200
    # A token signed with the old secret is not accepted after the deploy secret changes.
    monkeypatch.setenv("AUTH_SECRET", "different-test-secret-ABCDEFGHIJKLMNOPQRSTUVWXYZ-9876543210")
    refused(client.get("/api/auth/me", headers=headers(admin["token"])), 401, label="old token invalid after secret change")
    sign_in(client)  # signing in with the new secret works for the stored account
    # Without AUTH_SECRET there is no default and sign-in fails closed.
    monkeypatch.delenv("AUTH_SECRET", raising=False)
    no_secret = client.post("/api/auth/sign-in", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD})
    refused(no_secret, 503, contains="AUTH_SECRET", label="sign-in without AUTH_SECRET")


def test_m5_m6_m7_static_files_and_ci_are_complete():
    root = Path(__file__).resolve().parents[1]
    ci = (root / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "run: python -m pytest -q" in ci
    assert "pytest -q" in ci and "tests/" not in ci  # the command selects no folder or subset
    assert "testpaths = tests" in (root / "pytest.ini").read_text(encoding="utf-8")

    dockerfile = (root / "Dockerfile").read_text(encoding="utf-8")
    assert 'ENTRYPOINT ["uvicorn"]' in dockerfile
    assert 'CMD ["app.main:app", "--host", "0.0.0.0", "--port", "8000"]' in dockerfile
    for line in dockerfile.splitlines():
        if line.strip().startswith("COPY "):
            parts = line.split()
            sources = [p for p in parts[1:-1] if not p.startswith("--")]
            for source in sources:
                assert (root / source.rstrip("/")).exists(), f"Dockerfile COPY path missing: {source}"
    assert (root / "factory_stamped").is_dir() and (root / "vendor" / "store").is_dir() and (root / "vendor" / "blocks").is_dir()
    for script in ("scripts/deploy.sh", "scripts/check_env.py"):
        path = root / script
        assert path.is_file()
        assert path.stat().st_mode & stat.S_IXUSR, f"{script} is not executable"

    readme = (root / "README.md").read_text(encoding="utf-8")
    for word in [
        "DATA_DIR", "AUTH_SECRET", "TIME_ZONE", "PUBLIC_BASE_URL", "PLATFORM_ADMIN_EMAIL",
        "NOTIFY_CHANNEL", "SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASS", "DEFAULT_FROM_EMAIL",
        "SMTP_URL", "CHAT_TIMEOUT_SECONDS", "python -m pytest -q", "12 to 128", "15 minutes",
        "30 days", "-5 to 60", "-40 to 60", "same_person_decision", "strength", "not received",
    ]:
        assert word in readme, f"README missing stated fact/setting: {word}"

    # The settings checker passes on the test environment and refuses an invalid one.
    env = os.environ.copy()
    env.update(
        {
            "DATA_DIR": str(root / "tests" / "_check_env_tmp"),
            "AUTH_SECRET": "con101-test-secret-abcdefghijklmnopqrstuvwxyz-0123456789",
            "TIME_ZONE": "UTC",
            "PUBLIC_BASE_URL": "http://con101.test",
            "PLATFORM_ADMIN_EMAIL": "admin@example.com",
            "NOTIFY_CHANNEL": "smtp",
            "SMTP_HOST": "127.0.0.1",
            "SMTP_PORT": "2525",
        }
    )
    import subprocess, sys

    clean = subprocess.run([sys.executable, "scripts/check_env.py"], cwd=str(root), env=env, capture_output=True, text=True)
    assert clean.returncode == 0, clean.stderr
    bad_env = dict(env)
    bad_env["AUTH_SECRET"] = "short"
    bad_env["TIME_ZONE"] = "Mars/Olympus"
    bad = subprocess.run([sys.executable, "scripts/check_env.py"], cwd=str(root), env=bad_env, capture_output=True, text=True)
    assert bad.returncode != 0 and "AUTH_SECRET" in bad.stderr and "TIME_ZONE" in bad.stderr
    # The deployment checker refuses an unset first-administrator e-mail, and invalid notify/chat settings.
    no_admin_env = dict(env)
    no_admin_env["PLATFORM_ADMIN_EMAIL"] = ""
    no_admin_env["NOTIFY_CHANNEL"] = "carrier-pigeon"
    no_admin_env["CHAT_TIMEOUT_SECONDS"] = "not-a-number"
    no_admin = subprocess.run([sys.executable, "scripts/check_env.py"], cwd=str(root), env=no_admin_env, capture_output=True, text=True)
    assert no_admin.returncode != 0
    assert "PLATFORM_ADMIN_EMAIL" in no_admin.stderr
    assert "NOTIFY_CHANNEL" in no_admin.stderr and "CHAT_TIMEOUT_SECONDS" in no_admin.stderr
    # clean the temporary validation folder
    try:
        (root / "tests" / "_check_env_tmp").rmdir()
    except OSError:
        pass


def test_m8_missing_required_fields_422_names_field(client):
    admin = admin_session(client)
    token = admin["token"]
    refused(client.post("/api/pours", headers=headers(token), json={"element": "E", "location": "L", "mix": "M", "planned_date": "2024-01-01"}), 422, contains="reference", label="pour missing reference")
    refused(client.post("/api/pours", headers=headers(token), json={"reference": "P", "element": "E", "mix": "M", "planned_date": "2024-01-01"}), 422, contains="location", label="pour missing location")
    assert ok(client.get("/api/pours", headers=headers(token)))["total"] == 0
    refused(client.post("/api/auth/sign-in", json={"email": ADMIN_EMAIL}), 422, contains="password", label="sign-in missing password")
    refused(client.post("/api/users", headers=headers(token), json={"email": "a@b.com", "name": "A", "password": "Valid!Password2024"}), 422, contains="role", label="user missing role")
    refused(client.post("/api/ask", headers=headers(token), json={}), 422, contains="question", label="ask missing question")
    pour = create_pour(client, token, reference="P-M8")
    refused(client.post(f"/api/pours/{pour['pour_id']}/placement", headers=headers(token), json={}), 422, contains="placed_at", label="placement missing placed_at")
    inspection = raise_inspection(client, token, pour["pour_id"])
    refused(client.post(f"/api/inspections/{inspection['inspection_id']}/decision", headers=headers(token), json={"decision": "passed"}), 422, contains="reason", label="decision missing reason")
    refused(client.post(f"/api/non-conformances/x/corrections", headers=headers(token), json={"field": "requirement", "new_value": "x"}), 422, contains="reason", label="correction missing reason")
    assert ok(client.get(f"/api/pours/{pour['pour_id']}", headers=headers(token)))["stage"] == "inspection_requested"


def test_m9_fixed_set_values_422(client):
    admin = admin_session(client)
    token = admin["token"]
    refused(client.post("/api/users", headers=headers(token), json={"email": "a@b.com", "name": "A", "password": "Valid!Password2024", "role": "wizard"}), 422, contains="role", label="role outside fixed set")
    refused(client.get("/api/pours", headers=headers(token), params={"state": "bogus"}), 422, contains="state", label="pour state outside fixed set")
    refused(client.get("/api/inspections", headers=headers(token), params={"status": "bogus"}), 422, contains="status", label="inspection status outside fixed set")
    pour = create_pour(client, token, reference="P-M9")
    inspection = raise_inspection(client, token, pour["pour_id"])
    refused(client.post(f"/api/inspections/{inspection['inspection_id']}/decision", headers=headers(token), json={"decision": "maybe", "reason": "x"}), 422, contains="decision", label="decision outside fixed set")
    refused(client.post(f"/api/pours/{pour['pour_id']}/non-conformances", headers=headers(token), json={"requirement": "x", "kind": "bogus"}), 422, contains="kind", label="kind outside fixed set")
    refused(client.post(f"/api/pours/{pour['pour_id']}/corrections", headers=headers(token), json={"field": "bogus", "new_value": "x", "reason": "y"}), 422, contains="field", label="pour field outside fixed set")
    refused(client.post("/api/notifications/notify", headers=headers(token), json={"recipient_id": admin["user_id"], "kind": "bogus", "subject": "s", "message": "m"}), 422, contains="kind", label="notice kind outside fixed set")
    refused(client.post("/api/notifications/preferences", headers=headers(token), json={"channel": "bogus", "enabled": True}), 422, contains="channel", label="channel outside fixed set")
    refused(client.post("/api/removal-requests/x/decision", headers=headers(token), json={"decision": "maybe", "reason": "x", "element": "E"}), 422, contains="decision", label="removal decision outside fixed set")
    refused(client.post("/api/cylinder-sets/x/corrections", headers=headers(token), json={"field": "bogus", "new_value": "1", "reason": "x"}), 422, contains="field", label="cylinder field outside fixed set")


def test_m16_time_zone_uses_users_day(client, monkeypatch):
    monkeypatch.setenv("TIME_ZONE", "Pacific/Kiritimati")
    admin = admin_session(client)
    built = placed_pour(client, admin["token"], reference="P-TZ")
    user_today = datetime.datetime.now(ZoneInfo("Pacific/Kiritimati")).date()
    accepted = add_cylinder_set(client, admin["token"], built["pour_id"], count=1, cast_date=user_today.isoformat(), required=30, ages=[7])
    assert accepted["cast_date"] == user_today.isoformat()
    tomorrow = (user_today + datetime.timedelta(days=1)).isoformat()
    refused(
        client.post(
            f"/api/pours/{built['pour_id']}/cylinder-sets",
            headers=headers(admin["token"]),
            json={"cylinder_count": 1, "cast_date": tomorrow, "required_strength_mpa": 30, "break_ages_days": [7]},
        ),
        422,
        contains="cast_date",
        label="future day in users timezone",
    )


def test_m28_concurrent_double_press_changes_once(client):
    admin = admin_session(client)
    built = placed_pour(client, admin["token"], reference="P-M28") if False else None
    pour = create_pour(client, admin["token"], reference="P-M28")
    inspection = raise_inspection(client, admin["token"], pour["pour_id"])
    decide_inspection(client, admin["token"], inspection["inspection_id"], "passed")

    barrier = threading.Barrier(2)

    def attempt(test_client):
        barrier.wait(timeout=5)
        return test_client.post(
            f"/api/pours/{pour['pour_id']}/placement",
            headers=headers(admin["token"]),
            json={"placed_at": PAST_PLACED},
        )

    with TestClient(app) as other:
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(attempt, client), pool.submit(attempt, other)]
            results = [future.result(timeout=15) for future in futures]
    statuses = sorted(r.status_code for r in results)
    assert statuses == [200, 409], [(r.status_code, r.text) for r in results]
    fetched = ok(client.get(f"/api/pours/{pour['pour_id']}", headers=headers(admin["token"])))
    assert fetched["stage"] == "placed" and fetched["placed_at"] == PAST_PLACED
    placed_history = [h for h in fetched["history"] if h["action_type"] == "transition" and h["new_value"] == "placed"]
    assert len(placed_history) == 1


def test_p1_open_ncr_corrective_action_correction_accepted(client):
    admin = admin_session(client)
    pour = create_pour(client, admin["token"], reference="P-P1")
    ncr = raise_ncr(client, admin["token"], pour["pour_id"], requirement="Cover below 40 mm", kind="inspection")
    corrected = ok(
        client.post(
            f"/api/non-conformances/{ncr['ncr_id']}/corrections",
            headers=headers(admin["token"]),
            json={"field": "corrective_action", "new_value": "Cover corrected and re-inspected", "reason": "Recorded action"},
        ),
        "open NCR corrective action correction",
    )
    assert corrected["old_value"] == ""
    assert corrected["new_value"] == "Cover corrected and re-inspected"
    assert corrected["approval_invalidated"] is False
    detail = ok(client.get(f"/api/non-conformances/{ncr['ncr_id']}", headers=headers(admin["token"])))
    assert detail["status"] == "open" and detail["corrective_action"] == "Cover corrected and re-inspected"
    assert any(h["action_type"] == "correction" and h["old_value"] == "" for h in detail["history"])


def test_p2_pending_removal_reason_correction_accepted(client):
    admin = admin_session(client)
    built = placed_pour(client, admin["token"], reference="P-P2")
    removal = ok(
        client.post(
            f"/api/pours/{built['pour_id']}/removal-requests",
            headers=headers(admin["token"]),
            json={"element": "Column C2", "reason": "Curing complete"},
        ),
        "removal request",
    )
    corrected = ok(
        client.post(
            f"/api/removal-requests/{removal['removal_id']}/corrections",
            headers=headers(admin["token"]),
            json={"field": "reason", "new_value": "Curing period complete; strip carefully", "reason": "Clarified wording"},
        ),
        "pending removal reason correction",
    )
    assert corrected["old_value"] == "Curing complete"
    assert corrected["new_value"] == "Curing period complete; strip carefully"
    assert corrected["approval_invalidated"] is False
    detail = ok(client.get(f"/api/removal-requests/{removal['removal_id']}", headers=headers(admin["token"])))
    assert detail["status"] == "pending" and detail["approval_valid"] is False
    assert detail["reason"] == "Curing period complete; strip carefully"
    assert detail["history"]


def test_p4_notify_channel_setting_used(client, monkeypatch):
    monkeypatch.setenv("NOTIFY_CHANNEL", "slack")
    admin = admin_session(client)
    engineer = make_user(client, admin["token"], "slackuser@example.com", "Slack User", "site_engineer")
    client.smtp.clear()
    notice = ok(
        client.post(
            "/api/notifications/notify",
            headers=headers(admin["token"]),
            json={"recipient_id": engineer["user_id"], "kind": "admin_message", "subject": "Slack channel", "message": "Check channel setting."},
        ),
        "notice with configured slack channel",
    )
    assert notice["channel"] == "slack"
    assert notice["notice_id"]
    time.sleep(0.2)
    assert not client.smtp.messages


def test_governance_gate_keeps_distinct_requests_and_same_person_is_not_gated(client):
    from app.integrations import governance_adapter

    admin = admin_session(client)
    inspector = make_user(client, admin["token"], "gate-insp@example.com", "Gate Inspector", "inspector")
    pour = create_pour(client, admin["token"], reference="P-GATE")
    inspection = raise_inspection(client, admin["token"], pour["pour_id"])
    decide_inspection(client, inspector["token"], inspection["inspection_id"], "passed", "Gate pass")
    requests = governance_adapter.list_requests(
        admin["customer_id"],
        action_type="inspection_decision",
        target_id=inspection["inspection_id"],
    )
    assert requests, "no governance request was kept for the distinct-person decision"
    assert any(
        request["requester_id"] == admin["user_id"]
        and any(a["by"] == inspector["user_id"] for a in request.get("approvals", []))
        for request in requests
    )

    second = open_customer(client, admin["token"])
    pour2 = create_pour(client, second["token"], reference="P-GATE2")
    inspection2 = raise_inspection(client, second["token"], pour2["pour_id"])
    decided = decide_inspection(client, second["token"], inspection2["inspection_id"], "passed")
    assert decided["same_person_decision"] is True
    assert governance_adapter.list_requests(
        second["customer_id"],
        action_type="inspection_decision",
        target_id=inspection2["inspection_id"],
    ) == []


def test_blocks_are_wired_and_working(client, env):
    import hashlib

    from app.core import roles
    from app.core.errors import AppError
    from app.integrations import (
        audit_adapter,
        database_adapter,
        formula_adapter,
        notification_adapter,
        pint_adapter,
        rbac_adapter,
        storage_adapter,
        user_auth_adapter,
    )

    admin = admin_session(client)
    assert database_adapter.health() is True
    allowed, reason = rbac_adapter.check_permission(admin["customer_id"], admin["user_id"], roles.POUR_CREATE)
    assert allowed is True and reason
    assert rbac_adapter.other_eligible_decider_exists(admin["customer_id"], admin["user_id"], ("owner", "inspector", "quality_manager")) is False

    who = user_auth_adapter.who(admin["token"])
    assert who["id"] == admin["user_id"] and who["customer_id"] == admin["customer_id"]
    assert notification_adapter.preferences(admin["customer_id"], admin["user_id"]).get("preferences", {}).get("smtp", {}).get("*") is True

    logged = audit_adapter.log(
        admin["customer_id"],
        admin["user_id"],
        "block.check",
        resource_type="test",
        resource_id="one",
        details={"ok": True},
    )
    assert logged.get("status") == "success"
    proof = audit_adapter.verify_chain(admin["customer_id"])
    assert proof.get("verified") is True

    supported = formula_adapter.list_supported()
    assert set(supported) == {"arithmetic_step", "calendar_date_step", "pe_unit_convert"}
    arithmetic = formula_adapter.run_general("arithmetic_step", {"operator": "add", "a": 2, "b": 3})
    assert arithmetic["execution_result"] == 5.0
    with pytest.raises(ValueError):
        formula_adapter.run_general("concrete_volume", {"length_m": 1, "width_m": 1, "thickness_m": 1})

    assert pint_adapter.validate_temperature(20, "concrete") == 20.0
    with pytest.raises(AppError) as excinfo:
        pint_adapter.validate_temperature(70, "concrete")
    assert excinfo.value.status_code == 422

    raw = b"block storage bytes"
    stored = storage_adapter.store_bytes(admin["customer_id"], raw, "evidence.bin", owner=admin["user_id"], ncr_id="n1")
    assert stored["hash"] == hashlib.sha256(raw).hexdigest()
    got, meta = storage_adapter.retrieve_bytes(admin["customer_id"], stored["file_id"])
    assert got == raw and meta["filename"] == "evidence.bin"
    customer_folder = Path(env["data_dir"]) / "storage" / admin["customer_id"]
    assert customer_folder.is_dir() and any(customer_folder.iterdir())


def test_email_block_sends_when_provider_selected(client, monkeypatch):
    from app.integrations import email_adapter

    admin = admin_session(client)
    monkeypatch.setenv("EMAIL_PROVIDER", "smtp")
    assert email_adapter.provider_selected() == "smtp"
    client.smtp.clear()
    result = email_adapter.send_email("engineer@example.com", "Email block test", "Sent through the pulled email block.")
    assert result.get("sent") is True
    message = client.smtp.wait_for(lambda m: m["subject"] == "Email block test" and "engineer@example.com" in m["rcpt_tos"])
    assert message is not None and "pulled email block" in message["text"]


def test_p7_fresh_owner_sample_chain_and_real_delivery(client):
    admin = admin_session(client)
    token = admin["token"]
    pour = create_pour(client, token, reference="P-001")
    pour_id = pour["pour_id"]
    inspection = raise_inspection(client, token, pour_id, element="Column C2", stage="pre_placement")
    decided = ok(client.post(f"/api/inspections/{inspection['inspection_id']}/decision", headers=headers(token), json={"decision": "passed", "reason": "Reinforcement and cover verified"}), "sample decision")
    assert decided["same_person_decision"] is True and decided["pour_stage"] == "inspection_passed"
    ok(client.post(f"/api/pours/{pour_id}/placement", headers=headers(token), json={"placed_at": "2024-01-02T08:00:00+00:00"}), "sample placement")
    ok(client.post(f"/api/pours/{pour_id}/temperature-readings", headers=headers(token), json={"ambient_temp_c": 12.0, "concrete_temp_c": 18.5, "point": "North face", "taken_at": "2024-01-02T09:00:00+00:00"}), "sample reading")
    removal = ok(client.post(f"/api/pours/{pour_id}/removal-requests", headers=headers(token), json={"element": "Column C2", "reason": "Curing period complete; strip to inspect face"}), "sample removal")
    ok(client.post(f"/api/pours/{pour_id}/curing", headers=headers(token), json={}), "sample curing")
    rem_dec = ok(client.post(f"/api/removal-requests/{removal['removal_id']}/decision", headers=headers(token), json={"decision": "approved", "element": "Column C2", "reason": "Curing complete and edges protected"}), "sample removal decision")
    assert rem_dec["same_person_decision"] is True
    ok(client.post(f"/api/removal-requests/{removal['removal_id']}/complete", headers=headers(token), json={"removed_at": "2024-01-04T10:00:00+00:00"}), "sample removal complete")
    cy = ok(client.post(f"/api/pours/{pour_id}/cylinder-sets", headers=headers(token), json={"break_ages_days": [7], "cast_date": "2024-01-01", "cylinder_count": 1, "required_strength_mpa": 30}), "sample cylinder set")
    brk = ok(client.post(f"/api/cylinder-sets/{cy['cylinder_set_id']}/breaks", headers=headers(token), json={"break_date": "2024-01-08", "cylinder_number": 1, "strength_mpa": 35}), "sample break")
    assert brk["below_required_strength"] is False
    ncr = ok(client.post(f"/api/pours/{pour_id}/non-conformances", headers=headers(token), json={"kind": "inspection", "requirement": "Cover to reinforcement below specified 40 mm"}), "sample NCR")
    corrected = ok(client.post(f"/api/non-conformances/{ncr['ncr_id']}/corrections", headers=headers(token), json={"field": "corrective_action", "new_value": "Reinforcement cover corrected, re-inspected and signed off", "reason": "Added re-inspection detail"}), "sample NCR correction")
    assert corrected["old_value"] == ""
    uploaded = ok(client.post(f"/api/non-conformances/{ncr['ncr_id']}/photo", headers=headers(token), files={"photo": ("cover.jpg", b"cover evidence bytes", "image/jpeg")}), "sample photo")
    assert uploaded["photo_filename"] == "cover.jpg"
    served = client.get(f"/api/non-conformances/{ncr['ncr_id']}/photo", headers=headers(token))
    assert served.status_code == 200 and served.content == b"cover evidence bytes"
    closed_out = ok(client.post(f"/api/non-conformances/{ncr['ncr_id']}/close-out", headers=headers(token), json={"corrective_action": "Reinforcement cover corrected and re-inspected"}), "sample close-out")
    assert closed_out["same_person_decision"] is True
    closed_pour = ok(client.post(f"/api/pours/{pour_id}/close", headers=headers(token), json={}), "sample close pour")
    assert closed_pour["stage"] == "closed"
    listed = ok(client.get("/api/pours", headers=headers(token), params={"state": "closed"}))
    assert listed["total"] == 1 and listed["pours"][0]["pour_id"] == pour_id

    # The sample bad reset token is refused; a real reset notice reaches the local SMTP end.
    refused(client.post("/api/auth/reset-password", json={"token": "made-up-reset-token", "new_password": "ResetConcrete!2024"}), 422, contains="token", label="bad reset sample")
    client.smtp.clear()
    ok(client.post("/api/auth/forgot-password", json={"email": ADMIN_EMAIL}), "forgot password")
    mail = client.smtp.wait_for(lambda m: m["subject"] == "Reset your CON101 password" and ADMIN_EMAIL in m["rcpt_tos"])
    assert mail is not None, "real password-reset delivery was not observed at the local SMTP end"


def test_data_and_notices_persist_for_a_new_client(client, env):
    admin = admin_session(client)
    pour = create_pour(client, admin["token"], reference="P-PERSIST")
    client.smtp.clear()
    notice = ok(
        client.post(
            "/api/notifications/notify",
            headers=headers(admin["token"]),
            json={"recipient_id": admin["user_id"], "kind": "admin_message", "subject": "Persisted notice", "message": "This should survive a new client."},
        ),
        "persist notice",
    )
    assert client.smtp.wait_for(lambda m: "Persisted notice" in m["subject"]) is not None
    # A new application client (same store on disk) sees the same rows and kept notices.
    with TestClient(app) as second_client:
        fetched = ok(second_client.get(f"/api/pours/{pour['pour_id']}", headers=headers(admin["token"])))
        assert fetched["reference"] == "P-PERSIST"
        notices = ok(second_client.get("/api/notifications", headers=headers(admin["token"])))
        assert any(n["notice_id"] == notice["notice_id"] for n in notices["notices"])
        assert second_client.get("/api/health").status_code == 200


def test_round2_numeric_correction_values_are_normalized(client):
    admin = admin_session(client)
    built = placed_pour(client, admin["token"], reference="P-R2-NUM")
    reading = ok(
        client.post(
            f"/api/pours/{built['pour_id']}/temperature-readings",
            headers=headers(admin["token"]),
            json={
                "taken_at": "2024-01-02T09:00:00+00:00",
                "point": "North face",
                "concrete_temp_c": 18.5,
                "ambient_temp_c": 12.0,
            },
        ),
        "reading for numeric normalization",
    )
    fixed = ok(
        client.post(
            f"/api/temperature-readings/{reading['reading_id']}/corrections",
            headers=headers(admin["token"]),
            json={"field": "concrete_temp_c", "new_value": "21.5", "reason": "Thermometer re-read"},
        ),
        "reading value correction",
    )
    assert fixed["old_value"] == "18.5" and fixed["new_value"] == "21.5"
    readings = ok(client.get(f"/api/pours/{built['pour_id']}/temperature-readings", headers=headers(admin["token"])))
    assert readings["readings"][0]["concrete_temp_c"] == 21.5
    history = [h for h in readings["readings"][0]["history"] if h["field"] == "concrete_temp_c"]
    assert history and history[-1]["old_value"] == "18.5" and history[-1]["new_value"] == "21.5"


def test_round2_page_forms_have_names_and_no_outside_system_statement(client):
    from html.parser import HTMLParser

    root = Path(__file__).resolve().parents[1]
    markup = (root / "app" / "templates" / "index.html").read_text(encoding="utf-8")

    class FormNames(HTMLParser):
        def __init__(self):
            super().__init__()
            self.form = None
            self.fields: dict[str, list[str]] = {}

        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if tag == "form":
                self.form = attrs.get("id")
                self.fields.setdefault(self.form, [])
            elif tag in ("input", "select", "textarea") and self.form:
                if attrs.get("type") not in ("submit", "button"):
                    self.fields[self.form].append(attrs.get("name") or "")

        def handle_endtag(self, tag):
            if tag == "form":
                self.form = None

    parser = FormNames()
    parser.feed(markup)
    expected = {
        "pour-form": ["reference", "element", "location", "mix", "planned_date"],
        "inspection-form": ["pour_id", "element", "stage"],
        "reading-form": ["pour_id", "taken_at", "point", "concrete_temp_c", "ambient_temp_c"],
        "removal-form": ["pour_id", "element", "reason"],
        "cylinder-set-form": ["pour_id", "cylinder_count", "cast_date", "required_strength_mpa"],
        "ncr-form": ["pour_id", "requirement", "kind"],
        "admin-notice-form": ["recipient_id", "kind", "subject", "message"],
        "user-form": ["email", "name", "password", "role"],
        "customer-form": ["name", "admin_email", "admin_name", "admin_password"],
        "change-password-form": ["current_password", "new_password"],
        "ask-form": ["question"],
    }
    for form_id, names in expected.items():
        assert form_id in parser.fields, f"missing form {form_id}"
        for name in names:
            assert name in parser.fields[form_id], f"{form_id} is missing a field named {name} for formObject()"

    page = client.get("/")
    assert page.status_code == 200
    assert "no outside system" in page.text.lower()
    readme = (root / "README.md").read_text(encoding="utf-8").lower()
    assert "no outside system" in readme and "no third-party connector" in readme


def test_round2_invalid_notify_channel_and_chat_timeout_are_refused(client, monkeypatch):
    admin = admin_session(client)
    monkeypatch.setenv("NOTIFY_CHANNEL", "carrier-pigeon")
    bad_channel = client.post(
        "/api/notifications/notify",
        headers=headers(admin["token"]),
        json={
            "recipient_id": admin["user_id"],
            "kind": "admin_message",
            "subject": "Invalid channel",
            "message": "Should be refused loudly naming NOTIFY_CHANNEL.",
        },
    )
    refused(bad_channel, 503, contains="NOTIFY_CHANNEL", label="invalid NOTIFY_CHANNEL at run time")
    monkeypatch.setenv("NOTIFY_CHANNEL", "smtp")

    pour = create_pour(client, admin["token"], reference="P-R2-CHAT")
    monkeypatch.setenv("CHAT_TIMEOUT_SECONDS", "forever")
    bad_timeout = client.post(
        "/api/ask",
        headers=headers(admin["token"]),
        json={"question": "What pours are recorded for this customer?"},
    )
    refused(bad_timeout, 503, contains="CHAT_TIMEOUT_SECONDS", label="invalid CHAT_TIMEOUT_SECONDS at run time")


def test_round2_email_provider_selects_email_block_for_stored_notice(client, monkeypatch):
    admin = admin_session(client)
    monkeypatch.setenv("EMAIL_PROVIDER", "smtp")
    client.smtp.clear()
    notice = ok(
        client.post(
            "/api/notifications/notify",
            headers=headers(admin["token"]),
            json={
                "recipient_id": admin["user_id"],
                "kind": "admin_message",
                "subject": "Provider path notice",
                "message": "Delivered through the pulled email block because EMAIL_PROVIDER is set.",
            },
        ),
        "notice delivered through selected email provider",
    )
    assert notice["channel"] == "smtp"
    message = client.smtp.wait_for(
        lambda m: "Provider path notice" in m["subject"] and ADMIN_EMAIL in m["rcpt_tos"]
    )
    assert message is not None, "EMAIL_PROVIDER=smtp notice was not delivered through the email block"
    found = None
    deadline = time.time() + 3
    while time.time() < deadline:
        listing = ok(client.get("/api/notifications", headers=headers(admin["token"])))
        found = next((n for n in listing["notices"] if n["notice_id"] == notice["notice_id"]), None)
        if found and found["state"] == "sent":
            break
        time.sleep(0.05)
    assert found is not None and found["state"] == "sent" and found["sent_at"]

    monkeypatch.setenv("EMAIL_PROVIDER", "pigeon-post")
    invalid = client.post(
        "/api/notifications/notify",
        headers=headers(admin["token"]),
        json={
            "recipient_id": admin["user_id"],
            "kind": "admin_message",
            "subject": "Invalid provider",
            "message": "Should be refused loudly naming EMAIL_PROVIDER.",
        },
    )
    refused(invalid, 503, contains="EMAIL_PROVIDER", label="invalid EMAIL_PROVIDER at run time")
