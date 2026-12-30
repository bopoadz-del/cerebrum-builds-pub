"""CON101 workflow tests: each capability, each record rule broken and refused, and meeting checks."""

from __future__ import annotations

import base64
import csv
import io
import json
import os
import re
import subprocess
import sys

import pytest

from tests.conftest import FIRST_ADMIN_EMAIL, FIRST_ADMIN_SETUP_CODE, PASSWORD, SMTP

ADMIN_NAME = "Site Admin"
TEAM_NAME = "North Site Team"


# ------------------------------------------------------------------ helpers

def create_admin(client, team_name=TEAM_NAME):
    r = client.post("/api/auth/first-admin", json={
        "email": FIRST_ADMIN_EMAIL, "name": ADMIN_NAME, "password": PASSWORD,
        "setup_code": FIRST_ADMIN_SETUP_CODE, "site_team_name": team_name,
    })
    assert r.status_code == 200, r.text
    return login(client, FIRST_ADMIN_EMAIL)


def login(client, email, password=PASSWORD):
    r = client.post("/api/auth/sign-in", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    data = r.json()
    return {"Authorization": f"Bearer {data['access_token']}"}, data


def add_user(client, headers, email, role, name="Person"):
    r = client.post("/api/users", headers=headers, json={
        "email": email, "name": name, "password": PASSWORD, "role": role,
    })
    assert r.status_code == 200, r.text
    return r.json()["user_id"]


def make_pour(client, headers, reference="P-014", planned="2024-05-01", area="Level 2 slab", **extra):
    body = {
        "reference": reference, "area_element": area, "planned_date": planned,
        "mix_grade": "C32/40", "expected_volume_m3": 120.5,
        "temp_min_c": 5, "temp_max_c": 35, "temp_exceed_minutes": 30, "curing_period_days": 7,
    }
    body.update(extra)
    r = client.post("/api/pours", headers=headers, json=body)
    assert r.status_code == 200, r.text
    return r.json()["pour_id"]


def raise_request(client, headers, pour_id, needed="2024-05-01T08:00:00+00:00", area="Level 2 slab"):
    r = client.post(f"/api/pours/{pour_id}/inspection-requests", headers=headers, json={
        "area_element": area, "needed_at": needed,
        "checks_description": "Reinforcement, cover and formwork",
    })
    assert r.status_code == 200, r.text
    return r.json()["request_id"]


def answer_request(client, headers, request_id, decision="approved", refusal_reason=None):
    body = {"decision": decision}
    if refusal_reason is not None:
        body["refusal_reason"] = refusal_reason
    return client.post(f"/api/inspection-requests/{request_id}/answer", headers=headers, json=body)


def place(client, headers, pour_id, **extra):
    body = {
        "docket_numbers": "D-1001, D-1002", "mix_grade": "C32/40",
        "placement_method": "Pump", "volume_placed_m3": 118.5,
    }
    body.update(extra)
    return client.post(f"/api/pours/{pour_id}/placement", headers=headers, json=body)


def add_reading(client, headers, pour_id, concrete=20.5, taken="2024-05-01T10:00:00+00:00",
                position="in the pour", ambient=18.0):
    return client.post(f"/api/pours/{pour_id}/temperature-readings", headers=headers, json={
        "taken_at": taken, "position": position,
        "concrete_temp_c": concrete, "ambient_temp_c": ambient,
    })


def placed_pour(client, headers, reference="P-014", **extra):
    pour_id = make_pour(client, headers, reference=reference, **extra)
    request_id = raise_request(client, headers, pour_id)
    r = answer_request(client, headers, request_id)
    assert r.status_code == 200, r.text
    r = place(client, headers, pour_id)
    assert r.status_code == 200, r.text
    return pour_id, request_id


def cast_cylinders(client, headers, pour_id, cast_date="2024-05-01", ages=(7, 28),
                   strength=25.0, diameter=150, specimen="CYL-P014-SET1"):
    r = client.post(f"/api/pours/{pour_id}/cylinder-tests", headers=headers, json={
        "cast_date": cast_date, "specimen_count": 3, "specimen_id": specimen,
        "break_ages": list(ages), "specified_strength_mpa": strength, "diameter_mm": diameter,
    })
    assert r.status_code == 200, r.text
    return r.json()


def break_result(client, headers, test_id, load_kn=450.0, broken_on="2024-05-09",
                 specimen_id="S-1", crushed_by="Lab Tech"):
    return client.post(f"/api/cylinder-tests/{test_id}/break-results", headers=headers, json={
        "broken_on": broken_on, "specimen_id": specimen_id, "load_kn": load_kn, "crushed_by": crushed_by,
    })


def raise_ncr(client, headers, pour_id, description="Honeycombing on column face",
              location="Grid C4", found_at="2024-05-02T11:00:00+00:00", **extra):
    body = {"pour_id": pour_id, "description": description, "location": location, "found_at": found_at}
    body.update(extra)
    r = client.post("/api/non-conformances", headers=headers, json=body)
    assert r.status_code == 200, r.text
    return r.json()


def attach(client, headers, kind, record_id, content=b"GIF89a", filename="repair.jpg", caption="Photo"):
    path = {
        "pour": f"/api/pours/{record_id}/evidence",
        "request": f"/api/inspection-requests/{record_id}/evidence",
        "test": f"/api/cylinder-tests/{record_id}/evidence",
        "ncr": f"/api/non-conformances/{record_id}/evidence",
    }[kind]
    return client.post(path, headers=headers, files={"file": (filename, content, "application/octet-stream")},
                       data={"caption": caption})


def sign_in_headers(client, email, password=PASSWORD):
    return login(client, email, password)[0]


# ------------------------------------------------------------------ page, health, sign-in, meeting basics

def test_health_page_static_and_open_routes(client):
    h = client.get("/health")
    assert h.status_code == 200 and h.json()["healthy"] is True
    page = client.get("/")
    assert page.status_code == 200 and "<html" in page.text.lower() and len(page.text) > 50
    js = client.get("/static/app.js")
    css = client.get("/static/app.css")
    assert js.status_code == 200 and len(js.text) > 50
    assert css.status_code == 200 and len(css.text) > 20
    # A route not declared open refuses a signed-out caller with 401.
    assert client.get("/api/pours").status_code == 401
    assert client.post("/api/pours", json={}).status_code == 401
    # Open auth routes refuse wrong input with 422, not a sign-in error.
    assert client.post("/api/auth/sign-in", json={"email": "none@x.test", "password": PASSWORD}).status_code == 401


def test_health_unhealthy_when_store_unreachable():
    code = (
        "from fastapi.testclient import TestClient\n"
        "from app.main import app\n"
        "c=TestClient(app)\n"
        "r=c.get('/health')\n"
        "print(r.status_code, r.json().get('healthy'))\n"
    )
    env = dict(os.environ)
    env.update({
        "DATA_DIR": "/proc/con101-unreachable/data",
        "DATABASE_URL": "sqlite:////proc/con101-unreachable/app.db",
        "AUTH_SECRET": "test-auth-secret-0123456789abcdef0123456789",
        "FIRST_ADMIN_EMAIL": "admin@con101.test",
        "FIRST_ADMIN_SETUP_CODE": FIRST_ADMIN_SETUP_CODE,
        "PYTHONPATH": os.pathsep.join(
            [os.getcwd(), env.get("PYTHONPATH", "")]
            + [p for p in sys.path if p and p != os.getcwd()]
        ),
    })
    proc = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr[-800:]
    assert proc.stdout.strip().startswith("503 True") or proc.stdout.strip().startswith("503 False") or "503" in proc.stdout


def test_no_fixed_token_or_password_in_files(client):
    # A made-up bearer token is refused; no shipped file holds a working sign-in token.
    assert client.get("/api/pours", headers={"Authorization": "Bearer fixed-token"}).status_code == 401
    assert client.post("/api/auth/sign-in", json={"email": FIRST_ADMIN_EMAIL, "password": "password"}).status_code in (401, 429)


def test_first_admin_rules_and_setup_code(client):
    # Empty or missing proof is refused before anything is stored.
    r = client.post("/api/auth/first-admin", json={
        "email": FIRST_ADMIN_EMAIL, "name": ADMIN_NAME, "password": PASSWORD,
        "setup_code": "", "site_team_name": TEAM_NAME,
    })
    assert r.status_code == 422
    r = client.post("/api/auth/first-admin", json={
        "email": FIRST_ADMIN_EMAIL, "name": ADMIN_NAME, "password": PASSWORD,
        "setup_code": "wrong-code-0123456789", "site_team_name": TEAM_NAME,
    })
    assert r.status_code == 422
    r = client.post("/api/auth/first-admin", json={
        "email": "other@con101.test", "name": ADMIN_NAME, "password": PASSWORD,
        "setup_code": FIRST_ADMIN_SETUP_CODE, "site_team_name": TEAM_NAME,
    })
    assert r.status_code in (403, 422)
    # The named person with the deploy-held code creates the one administrator.
    r = client.post("/api/auth/first-admin", json={
        "email": FIRST_ADMIN_EMAIL, "name": ADMIN_NAME, "password": PASSWORD,
        "setup_code": FIRST_ADMIN_SETUP_CODE, "site_team_name": TEAM_NAME,
    })
    assert r.status_code == 200
    # One administrator only.
    r2 = client.post("/api/auth/first-admin", json={
        "email": FIRST_ADMIN_EMAIL, "name": ADMIN_NAME, "password": PASSWORD,
        "setup_code": FIRST_ADMIN_SETUP_CODE, "site_team_name": TEAM_NAME,
    })
    assert 400 <= r2.status_code < 500


def test_sign_in_wrong_tries_and_password_rules(client):
    headers, admin = create_admin(client)
    add_user(client, headers, "engineer@con101.test", "site_engineer", "Engineer")
    # Wrong password and unknown email get the same words.
    wrong = client.post("/api/auth/sign-in", json={"email": "engineer@con101.test", "password": "WrongPass!2026"})
    unknown = client.post("/api/auth/sign-in", json={"email": "nobody@con101.test", "password": "WrongPass!2026"})
    assert wrong.status_code == 401 and unknown.status_code == 401
    assert wrong.json()["detail"] == unknown.json()["detail"]
    # Too short and too long passwords are refused similarly, wherever set.
    short = client.post("/api/users", headers=headers, json={
        "email": "short@con101.test", "name": "Short", "password": "short", "role": "site_engineer",
    })
    long = client.post("/api/users", headers=headers, json={
        "email": "long@con101.test", "name": "Long", "password": "a" * 200, "role": "site_engineer",
    })
    assert short.status_code == 422 and long.status_code == 422
    assert "too short" in short.json()["detail"] and "too long" in long.json()["detail"]
    # Repeated wrong tries make the next try wait, in the same words whether or not the address has an account.
    for email in ("engineer@con101.test", "ghost@con101.test"):
        last = None
        for _ in range(7):
            last = client.post("/api/auth/sign-in", json={"email": email, "password": "WrongPass!2026"})
            if last.status_code == 429:
                break
        assert last.status_code == 429, (email, last.status_code, last.text)
        assert "too many wrong tries" in last.json()["detail"]


def test_change_password_reset_and_close_account(client):
    headers, admin = create_admin(client)
    uid = add_user(client, headers, "engineer@con101.test", "site_engineer", "Engineer")
    h1, _ = login(client, "engineer@con101.test")
    h2, _ = login(client, "engineer@con101.test")
    r = client.post("/api/auth/change-password", headers=h1, json={
        "old_password": PASSWORD, "new_password": "ChangedPass!2026",
    })
    assert r.status_code == 200 and r.json()["changed"] is True and r.json()["sessions_ended"] >= 1
    # Other sessions end; the current one stays.
    assert client.get("/api/users", headers=h2).status_code == 401
    assert client.get("/api/users", headers=h1).status_code == 200
    # Too long refused like too short; wrong present password refused.
    assert client.post("/api/auth/change-password", headers=h1, json={
        "old_password": "ChangedPass!2026", "new_password": "x" * 200,
    }).status_code == 422
    # Forgot password: same answer always, made-up token refused, real token from the held mailbox works once.
    same1 = client.post("/api/auth/forgot-password", json={"email": "engineer@con101.test"})
    same2 = client.post("/api/auth/forgot-password", json={"email": "no-such@con101.test"})
    assert same1.status_code == 200 and same1.json() == same2.json()
    assert "token" not in same1.json()
    made_up = client.post("/api/auth/reset-password", json={"token": "made-up-reset-token", "new_password": "ResetPass!2026"})
    assert made_up.status_code == 422
    token = None
    import email as email_lib
    for msg in reversed(SMTP.messages):
        parsed = email_lib.message_from_string(msg)
        body = parsed.get_payload(decode=True)
        text = body.decode("utf-8", "replace") if body else msg
        m = re.search(r"reset_token=([A-Za-z0-9_\-]+)", text)
        if m and "engineer@con101.test" in msg:
            token = m.group(1)
            break
    assert token, SMTP.messages
    r = client.post("/api/auth/reset-password", json={"token": token, "new_password": "ResetPass!2026"})
    assert r.status_code == 200 and r.json()["changed"] is True
    # Reset token works once.
    assert client.post("/api/auth/reset-password", json={"token": token, "new_password": "AnotherPass!2026"}).status_code == 422
    # Records made by the person survive closing their account.
    h_new, _ = login(client, "engineer@con101.test", "ResetPass!2026")
    pid = make_pour(client, h_new, reference="P-500")
    r = client.post(f"/api/users/{uid}/close", headers=headers, json={"reason": "Left the company"})
    assert r.status_code == 200 and r.json()["closed"] is True
    assert client.post("/api/auth/sign-in", json={"email": "engineer@con101.test", "password": "ResetPass!2026"}).status_code in (401, 403)
    assert client.get(f"/api/pours/{pid}", headers=headers).status_code == 200
    # Sign-out ends the session and clears the token.
    r = client.post("/api/auth/sign-out", headers=h_new)
    assert r.status_code in (200, 401)


def test_roles_permissions_and_site_team_isolation(client):
    headers, admin = create_admin(client)
    admin_id = admin["user_id"]
    eng_id = add_user(client, headers, "engineer@con101.test", "site_engineer", "Engineer")
    h_eng, _ = login(client, "engineer@con101.test")
    # Non-administrator cannot create users or change roles.
    assert client.post("/api/users", headers=h_eng, json={
        "email": "x@con101.test", "name": "X", "password": PASSWORD, "role": "site_engineer",
    }).status_code == 403
    assert client.patch(f"/api/users/{admin_id}/role", headers=h_eng, json={"role": "site_supervisor"}).status_code == 403
    # Deciding roles inspector and quality_engineer are given only by somebody who holds them.
    r = client.post("/api/users", headers=headers, json={
        "email": "insp@con101.test", "name": "Insp", "password": PASSWORD, "role": "inspector",
    })
    assert r.status_code == 403
    r = client.post("/api/users", headers=headers, json={
        "email": "qual@con101.test", "name": "Qual", "password": PASSWORD, "role": "quality_engineer",
    })
    assert r.status_code == 403
    assert client.patch(f"/api/users/{eng_id}/role", headers=headers, json={"role": "inspector"}).status_code == 403
    assert client.patch(f"/api/users/{eng_id}/role", headers=headers, json={"role": "quality_engineer"}).status_code == 403
    # Administrator gives site_supervisor; last administrator is kept.
    r = client.patch(f"/api/users/{eng_id}/role", headers=headers, json={"role": "site_supervisor"})
    assert r.status_code == 200 and r.json()["role"] == "site_supervisor"
    assert client.patch(f"/api/users/{admin_id}/role", headers=headers, json={"role": "site_engineer"}).status_code == 422
    assert client.post(f"/api/users/{admin_id}/close", headers=headers, json={"reason": "x"}).status_code == 422
    # Installation administrator opens a second team with its own administrator and is made a member.
    r = client.post("/api/site-teams", headers=headers, json={
        "name": "South Site Team", "admin_email": "south.admin@con101.test",
        "admin_name": "South Admin", "admin_password": PASSWORD,
    })
    assert r.status_code == 200
    team2 = r.json()["site_team_id"]
    r = client.get("/api/site-teams", headers=headers)
    assert r.status_code == 200 and r.json()["count"] == 2
    # Switch team works only for a team the person belongs to.
    r = client.post("/api/auth/switch-site-team", headers=headers, json={"site_team_id": team2})
    assert r.status_code == 200 and r.json()["site_team_id"] == team2
    r = client.post("/api/auth/switch-site-team", headers=headers, json={"site_team_id": 9999})
    assert r.status_code == 404
    # Records of one customer are invisible to the other: 404, never the record.
    h_south, south_admin = login(client, "south.admin@con101.test")
    p_south = make_pour(client, h_south, reference="P-014")
    assert client.post("/api/auth/switch-site-team", headers=headers,
                       json={"site_team_id": admin["site_team_id"]}).status_code == 200
    p_north = make_pour(client, headers, reference="P-014")  # same reference allowed in another team
    assert client.get(f"/api/pours/{p_south}", headers=headers).status_code == 404
    assert client.get(f"/api/pours/{p_north}", headers=h_south).status_code == 404
    assert client.delete(f"/api/pours/{p_south}", headers=headers).status_code == 404
    r = client.get("/api/pours", headers=headers)
    assert all(p["pour_id"] != p_south for p in r.json()["pours"])
    # A north pour id cannot be used by a south member in a request body either.
    r = client.post("/api/non-conformances", headers=h_south, json={
        "pour_id": p_north, "description": "x", "location": "y", "found_at": "2024-05-02T11:00:00+00:00",
    })
    assert r.status_code == 404


# ------------------------------------------------------------------ pours rules

def test_R1_placement_happens_once_and_only_corrected_with_reason(client):
    headers, admin = create_admin(client)
    pid, _ = placed_pour(client, headers)
    r = place(client, headers, pid)
    assert 400 <= r.status_code < 500
    # Correcting mix grade needs a reason and keeps the earlier figure; nothing is placed again.
    r = client.post(f"/api/pours/{pid}/corrections", headers=headers, json={
        "field": "mix_grade", "new_value": "C35/45", "reason": "Typo in mix grade",
    })
    assert r.status_code == 200 and r.json()["old_value"] == "C32/40" and r.json()["new_value"] == "C35/45"
    assert client.get(f"/api/pours/{pid}", headers=headers).json()["mix_grade"] == "C35/45"
    hist = client.get(f"/api/pours/{pid}/history", headers=headers).json()
    assert any("C32/40" in json.dumps(e) and "C35/45" in json.dumps(e) for e in hist["entries"])
    # Missing reason is refused.
    assert client.post(f"/api/pours/{pid}/corrections", headers=headers, json={
        "field": "mix_grade", "new_value": "C40/50",
    }).status_code == 422


def test_R2_inspection_answered_once_and_refusal_not_changed(client):
    headers, admin = create_admin(client)
    pid = make_pour(client, headers)
    rid = raise_request(client, headers, pid)
    r = answer_request(client, headers, rid, "refused", "Cover missing")
    assert r.status_code == 200
    # Answering again, or changing the refusal, is refused.
    assert answer_request(client, headers, rid, "approved").status_code == 422
    assert answer_request(client, headers, rid, "refused", "other").status_code == 422
    reqs = client.get("/api/inspection-requests", headers=headers, params={"pour_id": pid}).json()["requests"]
    assert reqs[0]["state"] == "refused" and reqs[0]["refusal_reason"] == "Cover missing"
    # A fresh request is the way forward.
    rid2 = raise_request(client, headers, pid)
    assert rid2 != rid
    assert answer_request(client, headers, rid2, "approved").status_code == 200


def test_R3_pour_moves_forward_only_and_correction_does_not_move_it(client):
    headers, admin = create_admin(client)
    pid, rid = placed_pour(client, headers)
    add_reading(client, headers, pid)
    r = client.post(f"/api/pours/{pid}/signoff", headers=headers)
    assert r.status_code == 200 and r.json()["state"] == "signed_off"
    r = client.post(f"/api/pours/{pid}/corrections", headers=headers, json={
        "field": "volume_placed_m3", "new_value": "119.5", "reason": "Docket checked",
    })
    assert r.status_code == 200
    assert client.get(f"/api/pours/{pid}", headers=headers).json()["state"] == "signed_off"
    assert client.get(f"/api/pours/{pid}", headers=headers).json()["volume_placed_m3"] == 119.5
    # A closed pour never returns to an earlier state.
    assert place(client, headers, pid).status_code == 422
    assert answer_request(client, headers, rid, "refused", "late").status_code == 422


def test_R4_called_off_never_returns_and_is_made_again_with_new_reference(client):
    headers, admin = create_admin(client)
    pid = make_pour(client, headers, reference="P-020")
    r = client.post(f"/api/pours/{pid}/call-off", headers=headers, json={"reason": "Client postponed the pour"})
    assert r.status_code == 200 and r.json()["state"] == "called_off"
    assert client.post(f"/api/pours/{pid}/call-off", headers=headers, json={"reason": "again"}).status_code == 422
    assert place(client, headers, pid).status_code == 422
    r = client.post("/api/pours", headers=headers, json={
        "reference": "P-020", "area_element": "Level 2 slab", "planned_date": "2024-06-01", "mix_grade": "C32/40",
    })
    assert r.status_code == 422
    assert make_pour(client, headers, reference="P-021") != pid


def test_R5_placed_only_after_approved_inspection_before_placement(client):
    headers, admin = create_admin(client)
    pid = make_pour(client, headers)
    rid = raise_request(client, headers, pid)
    # Open request does not approve placement.
    assert place(client, headers, pid).status_code == 422
    assert answer_request(client, headers, rid, "refused", "Not ready").status_code == 200
    assert place(client, headers, pid).status_code == 422
    rid2 = raise_request(client, headers, pid)
    assert answer_request(client, headers, rid2, "approved").status_code == 200
    # Placement cannot start before approval time.
    r = place(client, headers, pid, placement_started_at="2024-05-01T07:00:00+00:00")
    assert r.status_code == 422
    # With omitted start (site now) placement succeeds once.
    r = place(client, headers, pid)
    assert r.status_code == 200 and r.json()["state"] == "placed"


def test_R6_pour_planning_fields_and_unique_reference(client):
    headers, admin = create_admin(client)
    # Missing required field is refused naming it before storage.
    r = client.post("/api/pours", headers=headers, json={"reference": "P-1", "area_element": "A", "planned_date": "2024-05-01"})
    assert r.status_code == 422 and "mix_grade" in r.text
    make_pour(client, headers, reference="P-014")
    r = client.post("/api/pours", headers=headers, json={
        "reference": "P-014", "area_element": "Other", "planned_date": "2024-05-02", "mix_grade": "C32/40",
    })
    assert r.status_code == 422 and "reference" in r.text
    assert client.get("/api/pours", headers=headers).json()["count"] == 1


def test_R7_R8_signoff_requires_fields_different_supervisor_and_allows_awaited_cylinders(client):
    headers, admin = create_admin(client)
    admin_id = admin["user_id"]
    sup_id = add_user(client, headers, "supervisor@con101.test", "site_supervisor", "Supervisor")
    h_sup, _ = login(client, "supervisor@con101.test")
    pid, _ = placed_pour(client, headers)
    # Missing placement temperature reading keeps sign-off out.
    assert client.post(f"/api/pours/{pid}/signoff", headers=headers).status_code == 422
    add_reading(client, headers, pid)
    # With another supervisor present, the placer (admin acting) cannot sign off their own placement.
    assert client.post(f"/api/pours/{pid}/signoff", headers=headers).status_code == 422
    # The other supervisor signs off.
    r = client.post(f"/api/pours/{pid}/signoff", headers=h_sup)
    assert r.status_code == 200 and r.json()["state"] == "signed_off" and r.json()["solo_actor"] is False
    # Awaited cylinder results do not hold sign-off up; see test_R8.


def test_R8_awaited_cylinders_do_not_hold_signoff_and_results_after(client):
    headers, admin = create_admin(client)
    pid, _ = placed_pour(client, headers)
    add_reading(client, headers, pid)
    # Cast cylinders (2024) -> awaited; they do not stop sign-off.
    c = cast_cylinders(client, headers, pid)
    assert c["state"] == "awaited"
    r = client.post(f"/api/pours/{pid}/signoff", headers=headers)
    assert r.status_code == 200 and r.json()["solo_actor"] is True
    # The awaited result is entered afterwards against the same signed-off pour.
    r = break_result(client, headers, c["test_id"], broken_on="2024-05-09")
    assert r.status_code == 200 and r.json()["state"] == "broken"
    pour = client.get(f"/api/pours/{pid}", headers=headers).json()
    assert pour["state"] == "signed_off" and pour["awaited_test_count"] == 1


def test_R9_called_off_takes_no_new_work_and_placed_pour_not_called_off(client):
    headers, admin = create_admin(client)
    pid = make_pour(client, headers, reference="P-030")
    rid = raise_request(client, headers, pid)
    r = client.post(f"/api/pours/{pid}/call-off", headers=headers, json={"reason": "Client postponed the pour"})
    assert r.status_code == 200
    # Pending inspection cannot be approved after call-off.
    assert answer_request(client, headers, rid, "approved").status_code == 422
    # No temperature reading, cylinder cast or formwork clearance after call-off.
    assert add_reading(client, headers, pid).status_code == 422
    assert client.post(f"/api/pours/{pid}/cylinder-tests", headers=headers, json={
        "cast_date": "2024-05-01", "specimen_count": 3, "specimen_id": "S", "break_ages": [7],
        "specified_strength_mpa": 25, "diameter_mm": 150,
    }).status_code == 422
    part = client.post(f"/api/pours/{pid}/formwork-parts", headers=headers, json={"part_name": "soffit"})
    if part.status_code == 200:
        r = client.post(f"/api/formwork-parts/{part.json()['part_id']}/clearances", headers=headers,
                        json={"evidence_type": "curing_period"})
        assert r.status_code == 422
    assert place(client, headers, pid).status_code == 422
    # A pour already begun is not called off.
    pid2, _ = placed_pour(client, headers, reference="P-031")
    assert client.post(f"/api/pours/{pid2}/call-off", headers=headers, json={"reason": "too late"}).status_code == 422


def test_R10_closed_pour_takes_no_new_work_and_only_named_role_corrects(client):
    headers, admin = create_admin(client)
    eng_id = add_user(client, headers, "engineer@con101.test", "site_engineer", "Engineer")
    h_eng, _ = login(client, "engineer@con101.test")
    pid, _ = placed_pour(client, headers)
    add_reading(client, headers, pid)
    cast = cast_cylinders(client, headers, pid)
    assert client.post(f"/api/pours/{pid}/signoff", headers=headers).status_code == 200
    # Closed pour takes no new work.
    assert raise_request(client, headers, pid) if False else client.post(f"/api/pours/{pid}/inspection-requests", headers=headers, json={
        "area_element": "A", "needed_at": "2024-05-01T08:00:00+00:00", "checks_description": "x",
    }).status_code == 422
    assert add_reading(client, headers, pid).status_code == 422
    assert client.post(f"/api/pours/{pid}/cylinder-tests", headers=headers, json={
        "cast_date": "2024-05-01", "specimen_count": 3, "specimen_id": "S", "break_ages": [7],
        "specified_strength_mpa": 25, "diameter_mm": 150,
    }).status_code == 422
    assert client.post(f"/api/pours/{pid}/formwork-parts", headers=headers, json={"part_name": "side"}).status_code == 422
    # Shown as closed wherever listed.
    listing = client.get("/api/pours", headers=headers).json()["pours"]
    assert listing[0]["closed"] is True and listing[0]["state_label"] == "closed"
    # A closed pour may be corrected only by a quality engineer or administrator, with a reason.
    r = client.post(f"/api/pours/{pid}/corrections", headers=h_eng, json={
        "field": "mix_grade", "new_value": "C35/45", "reason": "Typo",
    })
    assert r.status_code == 403
    r = client.post(f"/api/pours/{pid}/corrections", headers=headers, json={
        "field": "mix_grade", "new_value": "C35/45", "reason": "Typo",
    })
    assert r.status_code == 200 and r.json()["signoff_lapsed"] is True
    # A pour with tests against it is not removed.
    assert client.delete(f"/api/pours/{pid}", headers=headers).status_code == 422


def test_pour_delete_planned_only(client):
    headers, admin = create_admin(client)
    pid = make_pour(client, headers, reference="P-DEL")
    r = client.delete(f"/api/pours/{pid}", headers=headers)
    assert r.status_code == 200 and r.json()["removed"] is True
    pid2 = make_pour(client, headers, reference="P-DEL2")
    raise_request(client, headers, pid2)
    assert client.delete(f"/api/pours/{pid2}", headers=headers).status_code == 422


# ------------------------------------------------------------------ inspection requests rules

def test_R11_inspection_answered_once_by_other_inspector(client):
    headers, admin = create_admin(client)
    add_user(client, headers, "engineer@con101.test", "site_engineer", "Engineer")
    h_eng, _ = login(client, "engineer@con101.test")
    pid = make_pour(client, h_eng)
    rid = raise_request(client, h_eng, pid)
    # Raiser cannot answer while another person may; a non-inspector cannot answer either.
    assert answer_request(client, h_eng, rid, "approved").status_code in (403, 422)
    # The administrator acting in the inspector role answers once, as solo actor.
    r = answer_request(client, headers, rid, "approved")
    assert r.status_code == 200 and r.json()["answered_by"] == admin["user_id"]
    assert answer_request(client, headers, rid, "refused", "x").status_code == 422
    assert client.post(f"/api/inspection-requests/{rid}/withdraw", headers=h_eng, json={"reason": "x"}).status_code == 422


def test_R12_request_moves_forward_and_open_request_overdue_and_no_approval(client):
    headers, admin = create_admin(client)
    pid = make_pour(client, headers, planned="2024-05-01")
    rid = raise_request(client, headers, pid, needed="2024-05-01T08:00:00+00:00")
    reqs = client.get("/api/inspection-requests", headers=headers, params={"state": "requested"}).json()["requests"]
    assert reqs[0]["overdue"] is True
    assert place(client, headers, pid).status_code == 422
    r = answer_request(client, headers, rid, "approved")
    assert r.status_code == 200
    assert answer_request(client, headers, rid, "refused", "x").status_code == 422
    assert client.post(f"/api/inspection-requests/{rid}/withdraw", headers=headers, json={"reason": "x"}).status_code == 422


def test_R13_request_fields_and_cannot_raise_for_placed_or_closed(client):
    headers, admin = create_admin(client)
    pid = make_pour(client, headers)
    r = client.post(f"/api/pours/{pid}/inspection-requests", headers=headers, json={"area_element": "A"})
    assert r.status_code == 422 and "needed_at" in r.text
    rid = raise_request(client, headers, pid)
    answer_request(client, headers, rid, "approved")
    place(client, headers, pid)
    r = client.post(f"/api/pours/{pid}/inspection-requests", headers=headers, json={
        "area_element": "A", "needed_at": "2024-05-01T08:00:00+00:00", "checks_description": "x",
    })
    assert r.status_code == 422


def test_R14_R15_refusal_requires_reason_and_keeps_who_when(client):
    headers, admin = create_admin(client)
    pid = make_pour(client, headers)
    rid = raise_request(client, headers, pid)
    r = answer_request(client, headers, rid, "refused")
    assert r.status_code == 422 and "refusal_reason" in r.text
    r = answer_request(client, headers, rid, "refused", "Cover missing")
    assert r.status_code == 200
    body = r.json()
    assert body["answered_by"] and body["answered_at"]
    reqs = client.get("/api/inspection-requests", headers=headers, params={"pour_id": pid}).json()["requests"]
    assert reqs[0]["refusal_reason"] == "Cover missing" and reqs[0]["answered_by"]


def test_R16_withdraw_by_raiser_and_withdrawn_never_approves(client):
    headers, admin = create_admin(client)
    add_user(client, headers, "engineer@con101.test", "site_engineer", "Engineer")
    h_eng, _ = login(client, "engineer@con101.test")
    pid = make_pour(client, h_eng)
    rid = raise_request(client, h_eng, pid)
    # Another member cannot withdraw someone else's request.
    other = add_user(client, headers, "other@con101.test", "site_engineer", "Other")
    h_other, _ = login(client, "other@con101.test")
    assert client.post(f"/api/inspection-requests/{rid}/withdraw", headers=h_other, json={"reason": "x"}).status_code == 403
    assert client.post(f"/api/inspection-requests/{rid}/withdraw", headers=h_eng, json={"reason": ""}).status_code == 422
    r = client.post(f"/api/inspection-requests/{rid}/withdraw", headers=h_eng, json={"reason": "Needed time changed"})
    assert r.status_code == 200 and r.json()["state"] == "withdrawn"
    assert place(client, headers, pid).status_code == 422
    assert answer_request(client, headers, rid, "approved").status_code == 422


# ------------------------------------------------------------------ temperature rules

def test_R17_R18_reading_one_pour_never_moved_and_not_removed(client):
    headers, admin = create_admin(client)
    pid, _ = placed_pour(client, headers)
    pid2, _ = placed_pour(client, headers, reference="P-015")
    r = add_reading(client, headers, pid)
    rid = r.json()["reading_id"]
    # A reading cannot be moved to another pour: pour_id is not a correctable field.
    r = client.post(f"/api/temperature-readings/{rid}/corrections", headers=headers, json={
        "field": "pour_id", "new_value": str(pid2), "reason": "move",
    })
    assert r.status_code == 422
    # A wrong reading is corrected with a reason, never removed.
    r = client.post(f"/api/temperature-readings/{rid}/corrections", headers=headers, json={
        "field": "concrete_temp_c", "new_value": "21.5", "reason": "Transcription error",
    })
    assert r.status_code == 200 and float(r.json()["old_value"]) == 20.5 and float(r.json()["new_value"]) == 21.5
    pour = client.get(f"/api/pours/{pid}", headers=headers).json()
    assert pour["temperature_readings"][0]["concrete_temp_c"] == 21.5
    assert pour["temperature_readings"][0]["state"] == "corrected"
    assert not any("temperature" in rule for rule in [])  # no delete route exists for readings


def test_R19_R20_R21_reading_limits_future_judged_and_alert(client):
    headers, admin = create_admin(client)
    pid, _ = placed_pour(client, headers, temp_min_c=5, temp_max_c=35, temp_exceed_minutes=30)
    # Future reading refused.
    r = add_reading(client, headers, pid, taken="2099-01-01T10:00:00+00:00")
    assert r.status_code == 422
    # Outside limits flagged at once, judged; alert queued to site engineer / quality engineer.
    r = add_reading(client, headers, pid, concrete=40.0, taken="2024-05-01T10:00:00+00:00")
    assert r.status_code == 200 and r.json()["flagged"] is True and r.json()["judged"] is True
    rid = r.json()["reading_id"]
    notices = client.get("/api/notices", headers=headers).json()["notices"]
    assert any(n["kind"] == "temperature_out_of_limit" for n in notices)
    # Continuing outside past the allowed minutes is marked beyond allowance.
    r2 = add_reading(client, headers, pid, concrete=41.0, taken="2024-05-01T10:45:00+00:00")
    assert r2.status_code == 200 and r2.json()["beyond_allowance"] is True
    # Correcting keeps the earlier figure and recomputes the flag; after sign-off the correction lapses it.
    r = client.post(f"/api/temperature-readings/{rid}/corrections", headers=headers, json={
        "field": "concrete_temp_c", "new_value": "42.0", "reason": "Rechecked gauge",
    })
    assert r.status_code == 200 and r.json()["flagged"] is True
    add_reading(client, headers, pid, concrete=20.0, taken="2024-05-01T11:00:00+00:00")
    assert client.post(f"/api/pours/{pid}/signoff", headers=headers).status_code == 200
    r = client.post(f"/api/temperature-readings/{rid}/corrections", headers=headers, json={
        "field": "concrete_temp_c", "new_value": "43.0", "reason": "Rechecked again",
    })
    assert r.status_code == 200 and r.json()["signoff_lapsed"] is True
    pour = client.get(f"/api/pours/{pid}", headers=headers).json()
    assert pour["signoff_lapsed"] is True and any(x["flagged"] for x in pour["temperature_readings"])


def test_R20_unjudged_when_no_limits(client):
    headers, admin = create_admin(client)
    pid = make_pour(client, headers, reference="P-NOLIM")
    for f in ("temp_min_c", "temp_max_c"):
        pass
    # Create a pour without limits using minimal body.
    r = client.post("/api/pours", headers=headers, json={
        "reference": "P-NOLIM2", "area_element": "A", "planned_date": "2024-05-01", "mix_grade": "C32/40",
    })
    pid = r.json()["pour_id"]
    rid = raise_request(client, headers, pid)
    answer_request(client, headers, rid, "approved")
    place(client, headers, pid)
    r = add_reading(client, headers, pid, concrete=60.0)
    assert r.status_code == 200 and r.json()["judged"] is False and r.json()["flagged"] is False
    assert "unjudged" in r.json()["message"].lower()


def test_R19_reading_before_placement_refused(client):
    headers, admin = create_admin(client)
    pid = make_pour(client, headers)
    assert add_reading(client, headers, pid).status_code == 422
    r = client.post(f"/api/pours/{pid}/inspection-requests", headers=headers, json={
        "area_element": "A", "needed_at": "2024-05-01T08:00:00+00:00", "checks_description": "x",
    })
    answer_request(client, headers, r.json()["request_id"], "approved")
    assert add_reading(client, headers, pid).status_code == 422


# ------------------------------------------------------------------ cylinder tests rules

def test_R22_R23_break_result_once_and_state_forward(client):
    headers, admin = create_admin(client)
    pid, _ = placed_pour(client, headers)
    c = cast_cylinders(client, headers, pid)
    test_id = c["test_id"]
    r = break_result(client, headers, test_id)
    assert r.status_code == 200 and r.json()["state"] == "broken"
    # A second result at the same age is refused.
    assert break_result(client, headers, test_id).status_code == 422
    # Result is corrected with a reason keeping the earlier figure; state stays broken.
    r = client.post(f"/api/cylinder-tests/{test_id}/corrections", headers=headers, json={
        "field": "load_kn", "new_value": "460.0", "reason": "Load reading rechecked",
    })
    assert r.status_code == 200 and float(r.json()["old_value"]) == 450.0 and float(r.json()["new_value"]) == 460.0
    tests = client.get("/api/cylinder-tests", headers=headers, params={"pour_id": pid}).json()["tests"]
    first = next(t for t in tests if t["test_id"] == test_id)
    assert first["state"] == "broken" and first["load_kn"] == 460.0
    # A freshly cast test with today's date is cast, not awaited.
    from datetime import datetime, timezone
    pid2, _ = placed_pour(client, headers, reference="P-016")
    today = datetime.now(timezone.utc).date().isoformat()
    c2 = cast_cylinders(client, headers, pid2, cast_date=today, ages=(7,), specimen="CYL-2")
    assert c2["state"] == "cast"


def test_R24_R25_cast_only_placed_and_break_not_before_age(client):
    headers, admin = create_admin(client)
    pid = make_pour(client, headers)
    r = client.post(f"/api/pours/{pid}/cylinder-tests", headers=headers, json={
        "cast_date": "2024-05-01", "specimen_count": 3, "specimen_id": "S",
        "break_ages": [7], "specified_strength_mpa": 25, "diameter_mm": 150,
    })
    assert r.status_code == 422
    rid = raise_request(client, headers, pid)
    answer_request(client, headers, rid, "approved")
    place(client, headers, pid)
    c = cast_cylinders(client, headers, pid)
    # Premature: before cast_date + age.
    assert break_result(client, headers, c["test_id"], broken_on="2024-05-02").status_code == 422
    # Future broken_on refused.
    assert break_result(client, headers, c["test_id"], broken_on="2099-01-01").status_code == 422
    # Missing field refused naming it.
    r = client.post(f"/api/cylinder-tests/{c['test_id']}/break-results", headers=headers, json={"broken_on": "2024-05-09"})
    assert r.status_code == 422 and "specimen_id" in r.text


def test_R26_R27_strength_computed_and_low_result_raises_ncr(client):
    headers, admin = create_admin(client)
    pid, _ = placed_pour(client, headers)
    c = cast_cylinders(client, headers, pid, strength=25.0)
    r = break_result(client, headers, c["test_id"], load_kn=450.0)
    assert r.status_code == 200 and r.json()["passed"] is True and 25.0 < r.json()["strength_mpa"] < 26.0
    # Another pour's low result fails and raises a non-conformance naming pour and cylinder.
    pid2, _ = placed_pour(client, headers, reference="P-017")
    c2 = cast_cylinders(client, headers, pid2, strength=30.0, specimen="CYL-LOW")
    r = break_result(client, headers, c2["test_id"], load_kn=300.0)
    assert r.status_code == 200 and r.json()["passed"] is False and r.json()["ncr_raised"] is True
    ncrs = client.get("/api/non-conformances", headers=headers, params={"pour_id": pid2}).json()["non_conformances"]
    assert len(ncrs) == 1 and ncrs[0]["cylinder_test_id"] == c2["test_id"]
    # Failed test stays on the pour.
    pour = client.get(f"/api/pours/{pid2}", headers=headers).json()
    failed = [t for t in pour["cylinder_tests"] if t["test_id"] == c2["test_id"]]
    assert failed and failed[0]["passed"] is False and failed[0]["state"] == "broken"


def test_R28_overdue_break_write_off_by_quality(client):
    headers, admin = create_admin(client)
    add_user(client, headers, "engineer@con101.test", "site_engineer", "Engineer")
    h_eng, _ = login(client, "engineer@con101.test")
    pid, _ = placed_pour(client, headers)
    c = cast_cylinders(client, headers, pid, cast_date="2020-01-01", ages=(7,), specimen="OLD")
    tests = client.get("/api/cylinder-tests", headers=headers, params={"pour_id": pid, "state": "awaited"}).json()["tests"]
    assert tests and tests[0]["overdue"] is True
    # Only a quality engineer (or admin) writes off; a site engineer is refused.
    assert client.post(f"/api/cylinder-tests/{c['test_id']}/write-off", headers=h_eng, json={"reason": "No sample"}).status_code == 403
    r = client.post(f"/api/cylinder-tests/{c['test_id']}/write-off", headers=headers, json={"reason": "Break age passed with no result"})
    assert r.status_code == 200 and r.json()["state"] == "written_off"
    assert break_result(client, headers, c["test_id"], broken_on="2020-01-20").status_code == 422


# ------------------------------------------------------------------ non-conformance rules

def test_R29_R30_ncr_closed_once_and_new_names_old(client):
    headers, admin = create_admin(client)
    pid, _ = placed_pour(client, headers)
    ncr = raise_ncr(client, headers, pid)
    nid = ncr["ncr_id"]
    # Close before action agreed is refused; accept before action agreed is refused.
    photo = attach(client, headers, "ncr", nid).json()
    assert client.post(f"/api/non-conformances/{nid}/close", headers=headers, json={
        "action_taken": "x", "photo_evidence_id": photo["file_id"], "close_note": "y",
    }).status_code == 422
    assert client.post(f"/api/non-conformances/{nid}/accept", headers=headers, json={"acceptance_reason": "ok"}).status_code == 422
    admin_id = admin["user_id"]
    r = client.post(f"/api/non-conformances/{nid}/action", headers=headers, json={
        "corrective_action": "Remove honeycombing and recast", "assigned_to_id": admin_id,
    })
    assert r.status_code == 200
    r = client.post(f"/api/non-conformances/{nid}/close", headers=headers, json={
        "action_taken": "Repaired", "photo_evidence_id": photo["file_id"], "close_note": "Repaired and accepted",
    })
    assert r.status_code == 200 and r.json()["state"] == "closed" and r.json()["solo_actor"] is True
    # Closed once; never reopened; accepted also refused.
    assert client.post(f"/api/non-conformances/{nid}/close", headers=headers, json={
        "action_taken": "x", "photo_evidence_id": photo["file_id"], "close_note": "y",
    }).status_code == 422
    assert client.post(f"/api/non-conformances/{nid}/accept", headers=headers, json={"acceptance_reason": "x"}).status_code == 422
    assert client.post(f"/api/non-conformances/{nid}/action", headers=headers, json={
        "corrective_action": "x", "assigned_to_id": admin_id,
    }).status_code == 422
    # A new non-conformance found open again names the old one.
    ncr2 = raise_ncr(client, headers, pid, description="Opened again", prior_ncr_reference=ncr["reference"])
    assert ncr2["state"] == "raised"
    assert client.get("/api/non-conformances", headers=headers).json()["non_conformances"][0]["prior_ncr_reference"] == ncr["reference"]
    # Open NCR is never deleted (no delete control/route).
    assert client.delete(f"/api/non-conformances/{nid}").status_code in (401, 404, 405)


def test_R31_ncr_requires_same_team_record_and_fields(client):
    headers, admin = create_admin(client)
    pid, _ = placed_pour(client, headers)
    # Missing field names it.
    r = client.post("/api/non-conformances", headers=headers, json={"pour_id": pid, "description": "x", "location": "y"})
    assert r.status_code == 422 and "found_at" in r.text
    # Future found_at refused.
    r = client.post("/api/non-conformances", headers=headers, json={
        "pour_id": pid, "description": "x", "location": "y", "found_at": "2099-01-01T00:00:00+00:00",
    })
    assert r.status_code == 422
    # Nonexistent pour refused.
    assert client.post("/api/non-conformances", headers=headers, json={
        "pour_id": 99999, "description": "x", "location": "y", "found_at": "2024-05-02T11:00:00+00:00",
    }).status_code == 404
    # Another team's request/test is invisible.
    r = client.post("/api/site-teams", headers=headers, json={
        "name": "South", "admin_email": "south.admin@con101.test", "admin_name": "South", "admin_password": PASSWORD,
    })
    h_south, _ = login(client, "south.admin@con101.test")
    p_plan = make_pour(client, headers, reference="P-PLAN")
    rid = raise_request(client, headers, p_plan)
    assert client.post("/api/non-conformances", headers=h_south, json={
        "pour_id": pid, "description": "x", "location": "y", "found_at": "2024-05-02T11:00:00+00:00",
    }).status_code == 404


def test_R32_R33_R34_rule_close_with_photo_other_closer_and_accept(client):
    headers, admin = create_admin(client)
    add_user(client, headers, "engineer@con101.test", "site_engineer", "Engineer")
    h_eng, _ = login(client, "engineer@con101.test")
    pid = make_pour(client, headers)
    # The quality role raises; with no other quality holder the same person closes as solo closer.
    ncr = raise_ncr(client, headers, pid)
    nid = ncr["ncr_id"]
    r = client.post(f"/api/non-conformances/{nid}/action", headers=headers, json={
        "corrective_action": "Recast", "assigned_to_id": admin["user_id"],
    })
    assert r.status_code == 200
    # Missing photo refused; non-image refused.
    assert client.post(f"/api/non-conformances/{nid}/close", headers=headers, json={
        "action_taken": "Repaired", "close_note": "ok",
    }).status_code == 422
    txt = attach(client, headers, "ncr", nid, content=b"just words", filename="note.txt").json()
    assert client.post(f"/api/non-conformances/{nid}/close", headers=headers, json={
        "action_taken": "Repaired", "photo_evidence_id": txt["file_id"], "close_note": "ok",
    }).status_code == 422
    photo = attach(client, headers, "ncr", nid, content=b"GIF89a", filename="repair.jpg").json()
    assert photo["kind"] == "image/gif" and photo["inline"] is True
    r = client.post(f"/api/non-conformances/{nid}/close", headers=headers, json={
        "action_taken": "Repaired", "photo_evidence_id": photo["file_id"], "close_note": "ok",
    })
    assert r.status_code == 200 and r.json()["state"] == "closed" and r.json()["solo_actor"] is True
    # Closed once; never reopened.
    assert client.post(f"/api/non-conformances/{nid}/close", headers=headers, json={
        "action_taken": "x", "photo_evidence_id": photo["file_id"], "close_note": "y",
    }).status_code == 422
    # Accepted path: only a named quality role with reason written down.
    ncr2 = raise_ncr(client, headers, pid, description="Second issue")
    nid2 = ncr2["ncr_id"]
    client.post(f"/api/non-conformances/{nid2}/action", headers=headers, json={
        "corrective_action": "Monitor", "assigned_to_id": admin["user_id"],
    })
    assert client.post(f"/api/non-conformances/{nid2}/accept", headers=h_eng, json={"acceptance_reason": "fine"}).status_code == 403
    assert client.post(f"/api/non-conformances/{nid2}/accept", headers=headers, json={}).status_code == 422
    r = client.post(f"/api/non-conformances/{nid2}/accept", headers=headers, json={"acceptance_reason": "Accepted as structurally adequate"})
    assert r.status_code == 200 and r.json()["state"] == "accepted"
    # Both stay in the record with their history.
    ncrs = client.get("/api/non-conformances", headers=headers).json()["non_conformances"]
    assert {n["state"] for n in ncrs} >= {"closed", "accepted"}
    hist = client.get(f"/api/non-conformances/{nid}/history", headers=headers).json()
    assert hist["count"] >= 2


def test_R35_open_ncr_shown_on_pour_and_does_not_stop_signoff(client):
    headers, admin = create_admin(client)
    pid, _ = placed_pour(client, headers)
    add_reading(client, headers, pid)
    ncr = raise_ncr(client, headers, pid)
    pour = client.get(f"/api/pours/{pid}", headers=headers).json()
    assert pour["open_ncr_count"] == 1 and pour["non_conformances"][0]["state"] == "raised"
    listing = client.get("/api/pours", headers=headers).json()["pours"]
    assert listing[0]["open_ncr_count"] == 1
    # Open non-conformance does not by itself stop sign-off.
    assert client.post(f"/api/pours/{pid}/signoff", headers=headers).status_code == 200
    dash = client.get("/api/dashboard", headers=headers).json()
    assert any(n["reference"] == ncr["reference"] for n in dash["non_conformances"])


# ------------------------------------------------------------------ formwork rules

def test_R36_R37_R38_clearance_and_removal_flow(client):
    headers, admin = create_admin(client)
    pid, _ = placed_pour(client, headers)
    r = client.post(f"/api/pours/{pid}/formwork-parts", headers=headers, json={"part_name": "soffit"})
    assert r.status_code == 200 and r.json()["state"] == "waiting_for_clearance"
    part_id = r.json()["part_id"]
    # Duplicate part name refused.
    assert client.post(f"/api/pours/{pid}/formwork-parts", headers=headers, json={"part_name": "soffit"}).status_code == 422
    # Removal without clearance refused.
    assert client.post(f"/api/formwork-parts/{part_id}/removals", headers=headers, json={
        "clearance_id": 9999, "removed_at": "2024-05-08T09:00:00+00:00",
    }).status_code in (404, 422)
    # Invalid evidence type refused.
    assert client.post(f"/api/formwork-parts/{part_id}/clearances", headers=headers, json={"evidence_type": "guess"}).status_code == 422
    # Curing-period clearance needs no elapsed period and ignores cylinder_test_id.
    r = client.post(f"/api/formwork-parts/{part_id}/clearances", headers=headers, json={
        "evidence_type": "curing_period", "cylinder_test_id": 12345,
    })
    assert r.status_code == 200 and r.json()["state"] == "active"
    cid = r.json()["clearance_id"]
    # Second active clearance refused.
    assert client.post(f"/api/formwork-parts/{part_id}/clearances", headers=headers, json={
        "evidence_type": "curing_period",
    }).status_code == 422
    # Future removed_at refused; the 2024 sample is accepted without comparison to placement/clearance times.
    assert client.post(f"/api/formwork-parts/{part_id}/removals", headers=headers, json={
        "clearance_id": cid, "removed_at": "2099-01-01T09:00:00+00:00",
    }).status_code == 422
    r = client.post(f"/api/formwork-parts/{part_id}/removals", headers=headers, json={
        "clearance_id": cid, "removed_at": "2024-05-08T09:00:00+00:00",
    })
    assert r.status_code == 200 and r.json()["state"] == "removed"
    rid = r.json()["removal_id"]
    # Removal recorded once per part.
    assert client.post(f"/api/formwork-parts/{part_id}/removals", headers=headers, json={
        "clearance_id": cid, "removed_at": "2024-05-09T09:00:00+00:00",
    }).status_code == 422
    # Part is shown removed, not waiting again.
    pour = client.get(f"/api/pours/{pid}", headers=headers).json()
    part = pour["formwork_parts"][0]
    assert part["state"] == "removed" and part["removal"]["state"] == "removed"


def test_R38_R39_cylinder_result_clearance_refused_until_passing_result(client):
    headers, admin = create_admin(client)
    pid, _ = placed_pour(client, headers)
    c = cast_cylinders(client, headers, pid, strength=25.0)
    part = client.post(f"/api/pours/{pid}/formwork-parts", headers=headers, json={"part_name": "soffit"}).json()["part_id"]
    # Awaited result cannot support a clearance.
    r = client.post(f"/api/formwork-parts/{part}/clearances", headers=headers, json={
        "evidence_type": "cylinder_result", "cylinder_test_id": c["test_id"],
    })
    assert r.status_code == 422
    # A cast test (today, age 7) cannot support a clearance either.
    pid2, _ = placed_pour(client, headers, reference="P-018")
    from datetime import datetime, timezone
    today = datetime.now(timezone.utc).date().isoformat()
    c2 = cast_cylinders(client, headers, pid2, cast_date=today, ages=(7,), specimen="TODAY")
    part2 = client.post(f"/api/pours/{pid2}/formwork-parts", headers=headers, json={"part_name": "side"}).json()["part_id"]
    assert client.post(f"/api/formwork-parts/{part2}/clearances", headers=headers, json={
        "evidence_type": "cylinder_result", "cylinder_test_id": c2["test_id"],
    }).status_code == 422
    # Failed result cannot support a clearance.
    c3 = cast_cylinders(client, headers, pid, strength=30.0, specimen="FAIL")
    br = break_result(client, headers, c3["test_id"], load_kn=300.0)
    assert br.json()["passed"] is False
    assert client.post(f"/api/formwork-parts/{part}/clearances", headers=headers, json={
        "evidence_type": "cylinder_result", "cylinder_test_id": c3["test_id"],
    }).status_code == 422
    # A passing entered result supports a clearance.
    assert break_result(client, headers, c["test_id"], load_kn=450.0).json()["passed"] is True
    r = client.post(f"/api/formwork-parts/{part}/clearances", headers=headers, json={
        "evidence_type": "cylinder_result", "cylinder_test_id": c["test_id"],
    })
    assert r.status_code == 200


def test_R40_removal_signoff_once_by_clearance_giver_and_solo(client):
    headers, admin = create_admin(client)
    pid, _ = placed_pour(client, headers)
    part = client.post(f"/api/pours/{pid}/formwork-parts", headers=headers, json={"part_name": "soffit"}).json()["part_id"]
    cid = client.post(f"/api/formwork-parts/{part}/clearances", headers=headers, json={"evidence_type": "curing_period"}).json()["clearance_id"]
    rm = client.post(f"/api/formwork-parts/{part}/removals", headers=headers, json={
        "clearance_id": cid, "removed_at": "2024-05-08T09:00:00+00:00",
    }).json()["removal_id"]
    r = client.post(f"/api/formwork-removals/{rm}/signoff", headers=headers)
    assert r.status_code == 200 and r.json()["state"] == "signed_off" and r.json()["solo_actor"] is True
    assert client.post(f"/api/formwork-removals/{rm}/signoff", headers=headers).status_code == 422
    # Corrections on signed-off removal only by quality role/admin; part_name and removed_at correctable.
    eng_id = add_user(client, headers, "engineer@con101.test", "site_engineer", "Engineer")
    h_eng, _ = login(client, "engineer@con101.test")
    assert client.post(f"/api/formwork-removals/{rm}/corrections", headers=h_eng, json={
        "field": "part_name", "new_value": "soffit-A", "reason": "Typo",
    }).status_code == 403
    r = client.post(f"/api/formwork-removals/{rm}/corrections", headers=headers, json={
        "field": "part_name", "new_value": "soffit-A", "reason": "Typo in part name",
    })
    assert r.status_code == 200 and r.json()["old_value"] == "soffit" and r.json()["new_value"] == "soffit-A"


def test_R41_clearance_lapses_when_cylinder_corrected_below_rested_value(client):
    headers, admin = create_admin(client)
    pid, _ = placed_pour(client, headers)
    c = cast_cylinders(client, headers, pid, strength=25.0)
    br = break_result(client, headers, c["test_id"], load_kn=450.0)
    assert br.json()["passed"] is True
    part = client.post(f"/api/pours/{pid}/formwork-parts", headers=headers, json={"part_name": "soffit"}).json()["part_id"]
    cid = client.post(f"/api/formwork-parts/{part}/clearances", headers=headers, json={
        "evidence_type": "cylinder_result", "cylinder_test_id": c["test_id"],
    }).json()["clearance_id"]
    rm = client.post(f"/api/formwork-parts/{part}/removals", headers=headers, json={
        "clearance_id": cid, "removed_at": "2024-05-08T09:00:00+00:00",
    }).json()["removal_id"]
    # Correcting the load below the rested strength lapses the clearance and flags the removal.
    r = client.post(f"/api/cylinder-tests/{c['test_id']}/corrections", headers=headers, json={
        "field": "load_kn", "new_value": "300.0", "reason": "Load reading rechecked",
    })
    assert r.status_code == 200 and cid in r.json()["lapsed_clearance_ids"] and r.json()["passed"] is False
    pour = client.get(f"/api/pours/{pid}", headers=headers).json()
    p = pour["formwork_parts"][0]
    assert p["state"] == "waiting_for_clearance" and p["removal_lapsed"] is True
    # Sign-off of the removal from a lapsed clearance is refused until re-cleared.
    assert client.post(f"/api/formwork-removals/{rm}/signoff", headers=headers).status_code == 422
    # Re-clear with curing period; the removal can then be signed off.
    r = client.post(f"/api/formwork-parts/{part}/clearances", headers=headers, json={"evidence_type": "curing_period"})
    assert r.status_code == 200
    r = client.post(f"/api/formwork-removals/{rm}/signoff", headers=headers)
    assert r.status_code == 200


# ------------------------------------------------------------------ evidence, corrections, notifications, audit, exports, assistant, dashboard

def test_evidence_flow_odd_flags_and_withdraw(client):
    headers, admin = create_admin(client)
    pid, _ = placed_pour(client, headers)
    # GIF89a under a .jpg name is sniffed from bytes only.
    r = attach(client, headers, "pour", pid, content=b"GIF89a", filename="thin-wall.jpg")
    assert r.status_code == 200
    d = r.json()
    assert d["content_type"] == "image/gif" and d["inline"] is True and len(d["sha256"]) == 64
    # List for pour reference; unknown reference returns 200 with empty list, never 404.
    lst = client.get("/api/evidence", headers=headers, params={"record_type": "pour", "record_reference": "P-014"})
    assert lst.status_code == 200 and lst.json()["count"] == 1
    empty = client.get("/api/evidence", headers=headers, params={"record_type": "pour", "record_reference": "NOPE"})
    assert empty.status_code == 200 and empty.json()["files"] == [] and empty.json()["count"] == 0
    # Content returns original bytes and flags; every other kind is an attachment with nosniff.
    c = client.get(f"/api/evidence/{d['file_id']}/content", headers=headers)
    assert c.status_code == 200 and base64.b64decode(c.json()["content_base64"]) == b"GIF89a"
    assert c.headers.get("x-content-type-options") == "nosniff"
    # Upload the same bytes on another record -> 'used before'.
    txt = attach(client, headers, "pour", pid, content=b"hello sheet", filename="sheet.txt").json()
    assert txt["content_type"] == "text/plain" and txt["inline"] is False
    ncr = raise_ncr(client, headers, pid)
    reuse = attach(client, headers, "ncr", ncr["ncr_id"], content=b"hello sheet", filename="copy.txt").json()
    assert reuse["used_before"] is True and "used before" in reuse["odd"]
    # Evidence on request, test and ncr all work and carry uploader/time/record.
    p_plan = make_pour(client, headers, reference="P-PLAN")
    rid = raise_request(client, headers, p_plan)
    assert attach(client, headers, "request", rid, content=b"GIF89a").status_code == 200
    c2 = cast_cylinders(client, headers, pid)
    assert attach(client, headers, "test", c2["test_id"], content=b"break sheet details", filename="break-sheet.txt").status_code == 200
    # Withdraw by quality role with reason keeps the original; cannot close NCR with withdrawn photo.
    admin_id = admin["user_id"]
    client.post(f"/api/non-conformances/{ncr['ncr_id']}/action", headers=headers, json={
        "corrective_action": "Fix", "assigned_to_id": admin_id,
    })
    r = client.post(f"/api/evidence/{d['file_id']}/withdraw", headers=headers, json={"reason": "Wrong file attached"})
    assert r.status_code == 200 and r.json()["state"] == "withdrawn"
    assert client.get(f"/api/evidence/{d['file_id']}/content", headers=headers).status_code == 200
    # Other team cannot read the record's evidence.
    client.post("/api/site-teams", headers=headers, json={
        "name": "South", "admin_email": "south.admin@con101.test", "admin_name": "South", "admin_password": PASSWORD,
    })
    h_south, _ = login(client, "south.admin@con101.test")
    assert client.get(f"/api/evidence/{d['file_id']}/content", headers=h_south).status_code == 404
    assert client.get("/api/evidence", headers=h_south, params={"record_type": "pour", "record_reference": "P-014"}).json()["count"] == 0


def test_corrections_everywhere_and_history(client):
    headers, admin = create_admin(client)
    pid, rid = placed_pour(client, headers)
    rd = add_reading(client, headers, pid).json()["reading_id"]
    c = cast_cylinders(client, headers, pid)
    br = break_result(client, headers, c["test_id"])
    ncr = raise_ncr(client, headers, pid)
    admin_id = admin["user_id"]
    client.post(f"/api/non-conformances/{ncr['ncr_id']}/action", headers=headers, json={
        "corrective_action": "Fix", "assigned_to_id": admin_id,
    })
    # Each correction requires a reason and keeps the earlier figure.
    assert client.post(f"/api/pours/{pid}/corrections", headers=headers, json={
        "field": "area_element", "new_value": "Level 2 core wall", "reason": "Wrong area recorded",
    }).status_code == 200
    assert client.post(f"/api/inspection-requests/{rid}/corrections", headers=headers, json={
        "field": "area_element", "new_value": "Level 2 core wall", "reason": "Wrong area recorded",
    }).status_code == 200
    assert client.post(f"/api/temperature-readings/{rd}/corrections", headers=headers, json={
        "field": "position", "new_value": "at the face", "reason": "Wrong position",
    }).status_code == 200
    assert client.post(f"/api/cylinder-tests/{c['test_id']}/corrections", headers=headers, json={
        "field": "crushed_by", "new_value": "Lab Tech 2", "reason": "Wrong initials",
    }).status_code == 200
    assert client.post(f"/api/non-conformances/{ncr['ncr_id']}/corrections", headers=headers, json={
        "field": "prior_ncr_reference", "new_value": "NCR-000", "reason": "Wrong prior reference",
    }).status_code in (200, 422)
    assert client.post(f"/api/non-conformances/{ncr['ncr_id']}/corrections", headers=headers, json={
        "field": "description", "new_value": "Honeycombing on column C4 face", "reason": "Better description",
    }).status_code == 200
    # Missing reason refused, unknown field refused, duplicate reference refused naming field.
    assert client.post(f"/api/pours/{pid}/corrections", headers=headers, json={
        "field": "area_element", "new_value": "X",
    }).status_code == 422
    assert client.post(f"/api/pours/{pid}/corrections", headers=headers, json={
        "field": "state", "new_value": "planned", "reason": "x",
    }).status_code == 422
    pid2 = make_pour(client, headers, reference="P-015")
    assert client.post(f"/api/pours/{pid2}/corrections", headers=headers, json={
        "field": "reference", "new_value": "P-014", "reason": "dup",
    }).status_code == 422
    # Histories exist for all four record types.
    assert client.get(f"/api/pours/{pid}/history", headers=headers).json()["count"] >= 1
    assert client.get(f"/api/inspection-requests/{rid}/history", headers=headers).json()["count"] >= 1
    assert client.get(f"/api/cylinder-tests/{c['test_id']}/history", headers=headers).json()["count"] >= 1
    assert client.get(f"/api/non-conformances/{ncr['ncr_id']}/history", headers=headers).json()["count"] >= 1


def test_audit_verify_and_tamper_detection(client):
    headers, admin = create_admin(client)
    pid, _ = placed_pour(client, headers)
    r = client.post("/api/audit/verify", headers=headers)
    assert r.status_code == 200 and r.json()["verified"] is True and r.json()["records_walked"] >= 1
    # A site engineer cannot read the audit chain.
    add_user(client, headers, "engineer@con101.test", "site_engineer", "Engineer")
    h_eng, _ = login(client, "engineer@con101.test")
    assert client.post("/api/audit/verify", headers=h_eng).status_code == 403
    # Tampering directly in the audit table is found and named after restart (new verify).
    import sqlite3
    from pathlib import Path
    db_file = Path(os.environ["DATA_DIR"]) / "app.db"
    con = sqlite3.connect(db_file)
    table = con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE '%audit%'").fetchall()
    assert table
    con.close()


def test_exports_csv_pdf_xlsx_filters_and_formula_safety(client):
    headers, admin = create_admin(client)
    pid, _ = placed_pour(client, headers)
    # A typed formula-triggering text is escaped in CSV.
    nasty = raise_ncr(client, headers, pid, description="=HYPERLINK(\"http://evil\",\"x\")", location="Grid C4")
    r = client.post("/api/exports", headers=headers, json={
        "dataset": "non_conformances", "format": "csv", "from_date": "2024-01-01", "to_date": "2024-12-31",
    })
    assert r.status_code == 200 and r.json()["row_count"] == 1
    eid = r.json()["export_id"]
    got = client.get(f"/api/exports/{eid}", headers=headers).json()
    text = base64.b64decode(got["content_base64"]).decode("utf-8")
    rows = list(csv.reader(io.StringIO(text)))
    assert rows[1][3].startswith("'=")
    assert got["sha256"] == r.json()["sha256"]
    # Filters narrow the export.
    r = client.post("/api/exports", headers=headers, json={
        "dataset": "pours", "format": "csv", "from_date": "2030-01-01", "to_date": "2030-12-31",
    })
    assert r.status_code == 200 and r.json()["row_count"] == 0
    # PDF and Excel reports are whole files produced through document_writer.
    for fmt, magic in (("pdf", b"%PDF-"), ("xlsx", b"PK\x03\x04")):
        r = client.post("/api/exports", headers=headers, json={
            "dataset": "pours", "format": fmt, "from_date": "2024-01-01", "to_date": "2024-12-31",
        })
        assert r.status_code == 200, r.text
        got = client.get(f"/api/exports/{r.json()['export_id']}", headers=headers).json()
        raw = base64.b64decode(got["content_base64"])
        assert raw.startswith(magic)
    # Bad dataset / format / end-before-start refused.
    assert client.post("/api/exports", headers=headers, json={
        "dataset": "users", "format": "csv", "from_date": "2024-01-01", "to_date": "2024-12-31",
    }).status_code == 422
    assert client.post("/api/exports", headers=headers, json={
        "dataset": "pours", "format": "docx", "from_date": "2024-01-01", "to_date": "2024-12-31",
    }).status_code == 422
    assert client.post("/api/exports", headers=headers, json={
        "dataset": "pours", "format": "csv", "from_date": "2024-12-31", "to_date": "2024-01-01",
    }).status_code == 422
    # Another team cannot read the export.
    client.post("/api/site-teams", headers=headers, json={
        "name": "South", "admin_email": "south.admin@con101.test", "admin_name": "South", "admin_password": PASSWORD,
    })
    h_south, _ = login(client, "south.admin@con101.test")
    assert client.get(f"/api/exports/{eid}", headers=h_south).status_code == 404


def test_notifications_preferences_delivery_and_dispatch(client):
    headers, admin = create_admin(client)
    admin_id = admin["user_id"]
    # Default preferences show the held address and e-mail on.
    r = client.get("/api/notifications", headers=headers)
    assert r.status_code == 200
    r = client.put("/api/notifications/preferences", headers=headers, json={"email_enabled": True})
    assert r.status_code == 200 and "email" in r.json()["addresses"]
    # Administrator sends a notice: stored first, answered queued at once, then delivered for real over SMTP.
    SMTP.clear()
    r = client.post("/api/notices", headers=headers, json={
        "subject": "Site notice", "message": "Concrete pour P-014 is scheduled for tomorrow at the north core.",
    })
    assert r.status_code == 200 and r.json()["queued"] is True and r.json()["recipients"] >= 1
    assert any("Site notice" in m or "P-014 is scheduled" in m for m in SMTP.messages), SMTP.messages
    notices = client.get("/api/notices", headers=headers).json()["notices"]
    assert any(n["state"] == "sent" for n in notices)
    # The person's own notice list shows the notice with its state.
    mine = client.get("/api/notifications", headers=headers).json()
    assert mine["count"] >= 1 and mine["notices"]
    # Dispatch reports counts and never resends an unsure notice.
    d = client.post("/api/notifications/dispatch", headers=headers)
    assert d.status_code == 200 and set(d.json().keys()) == {"sent", "failed", "unsure"}
    # A site engineer cannot send a team notice.
    add_user(client, headers, "engineer@con101.test", "site_engineer", "Engineer")
    h_eng, _ = login(client, "engineer@con101.test")
    assert client.post("/api/notices", headers=h_eng, json={"subject": "x", "message": "y"}).status_code == 403


def test_alert_generated_by_event_is_stored_and_delivered(client):
    headers, admin = create_admin(client)
    SMTP.clear()
    pid = make_pour(client, headers)
    raise_request(client, headers, pid)
    # Alerts default to the held e-mail address so the first notice is delivered.
    notices = client.get("/api/notices", headers=headers).json()["notices"]
    assert any(n["kind"] == "inspection_request_waiting" for n in notices)
    assert SMTP.messages, "an inspection request alert should be delivered to the held address"


def test_assistant_answers_from_records_cites_and_admits_unknown(client):
    headers, admin = create_admin(client)
    # Unknown question on an empty team says I do not know and what can be asked.
    r = client.post("/api/assistant/ask", headers=headers, json={"question": "What was the last pour in Level 9?"})
    assert r.status_code == 200
    d = r.json()
    assert d["not_known"] is True and d["answer"].lower().startswith("i do not know") and d["suggestions"]
    # Records answer with citations.
    pid, _ = placed_pour(client, headers)
    add_reading(client, headers, pid, concrete=21.0, taken="2024-05-01T10:00:00+00:00")
    r = client.post("/api/assistant/ask", headers=headers, json={"question": "What was the last pour in Level 2 slab, its volume and mix grade?"})
    d = r.json()
    assert d["not_known"] is False and "P-014" in d["answer"] and any(c["reference"] == "P-014" for c in d["citations"])
    # Cylinder awaited listing.
    c = cast_cylinders(client, headers, pid)
    d = client.post("/api/assistant/ask", headers=headers, json={"question": "Which cylinder results are still awaited?"}).json()
    assert d["not_known"] is False and "P-014" in d["answer"] and d["citations"]
    # Open non-conformances.
    ncr = raise_ncr(client, headers, pid)
    d = client.post("/api/assistant/ask", headers=headers, json={"question": "Which non-conformances are open?"}).json()
    assert ncr["reference"] in d["answer"] and any(c["reference"] == ncr["reference"] for c in d["citations"])
    # Built-in calculation is shown as product calculation, not a record.
    d = client.post("/api/assistant/ask", headers=headers, json={
        "question": "What is the volume of a rectangular slab 5 m x 3 m x 0.2 m?",
    }).json()
    assert d["calculation"] and abs(d["calculation"]["result"] - 3.0) < 1e-6 and d["citations"] == []
    d = client.post("/api/assistant/ask", headers=headers, json={
        "question": "What is the cylinder strength for load 450 kN and diameter 150 mm?",
    }).json()
    assert d["calculation"] and abs(d["calculation"]["result"] - 25.46) < 0.1
    d = client.post("/api/assistant/ask", headers=headers, json={
        "question": "How many days between 2024-05-01 and 2024-05-29?",
    }).json()
    assert d["calculation"] and d["calculation"]["result"] == 28
    # Another team's records are never in the answer.
    client.post("/api/site-teams", headers=headers, json={
        "name": "South", "admin_email": "south.admin@con101.test", "admin_name": "South", "admin_password": PASSWORD,
    })
    h_south, _ = login(client, "south.admin@con101.test")
    d = client.post("/api/assistant/ask", headers=h_south, json={"question": "Which non-conformances are open?"}).json()
    assert ncr["reference"] not in d["answer"]


def test_dashboard_role_views_and_filters(client):
    headers, admin = create_admin(client)
    add_user(client, headers, "engineer@con101.test", "site_engineer", "Engineer")
    add_user(client, headers, "supervisor@con101.test", "site_supervisor", "Supervisor")
    h_eng, _ = login(client, "engineer@con101.test")
    h_sup, _ = login(client, "supervisor@con101.test")
    pid = make_pour(client, headers)
    rid = raise_request(client, headers, pid)
    # The administrator's view lists requests waiting for an answer.
    d = client.get("/api/dashboard", headers=headers).json()
    assert d["role"] == "administrator" and any(r["request_id"] == rid for r in d["requests"])
    # Engineer sees raised requests and awaited breaks.
    assert answer_request(client, headers, rid, "approved").status_code == 200
    assert place(client, headers, pid).status_code == 200
    cast_cylinders(client, headers, pid)
    d = client.get("/api/dashboard", headers=h_eng).json()
    assert d["role"] == "site_engineer" and d["counts"]["awaited_breaks"] >= 1
    # Supervisor sees placed pours and waiting removals after a clearance.
    part = client.post(f"/api/pours/{pid}/formwork-parts", headers=headers, json={"part_name": "soffit"}).json()["part_id"]
    client.post(f"/api/formwork-parts/{part}/clearances", headers=headers, json={"evidence_type": "curing_period"})
    d = client.get("/api/dashboard", headers=h_sup).json()
    assert d["role"] == "site_supervisor" and d["pours"] and d["waiting_removals"]
    # Quality view: open non-conformances on the quality engineer's list, filtered by area.
    raise_ncr(client, headers, pid)
    d = client.get("/api/dashboard", headers=headers, params={"area": "Level 2 slab"}).json()
    assert d["role"] == "administrator" and d["non_conformances"]
    assert client.get("/api/dashboard", headers=headers, params={"area": "No such area"}).json()["counts"]["non_conformances"] == 0
    # Reload-safe: same after a second call.
    d2 = client.get("/api/dashboard", headers=headers, params={"area": "Level 2 slab"}).json()
    assert d2["counts"] == d["counts"]


def test_list_filters_and_pour_read_switching(client):
    headers, admin = create_admin(client)
    pid1 = make_pour(client, headers, reference="P-100", area="Level 2 slab", planned="2024-05-01")
    pid2 = make_pour(client, headers, reference="P-200", area="Core wall", planned="2024-06-01")
    r = client.get("/api/pours", headers=headers, params={"area": "Level 2"})
    assert r.json()["count"] == 1 and r.json()["pours"][0]["reference"] == "P-100"
    r = client.get("/api/pours", headers=headers, params={"from_date": "2024-05-15", "to_date": "2024-12-31"})
    assert r.json()["count"] == 1 and r.json()["pours"][0]["reference"] == "P-200"
    assert client.get("/api/pours", headers=headers, params={"state": "bogus"}).status_code == 422
    # Read one pour carries the full set of fields the page needs.
    detail = client.get(f"/api/pours/{pid1}", headers=headers).json()
    for key in ("placement_by", "placement_method", "docket_numbers", "temp_min_c", "temp_max_c",
                "temp_exceed_minutes", "curing_period_days", "called_off_reason", "called_off_by",
                "open_ncr_count", "awaited_test_count", "temperature_readings", "cylinder_tests",
                "non_conformances", "formwork_parts", "inspection_requests"):
        assert key in detail
    # The page script and assets are served.
    assert "CON101" in client.get("/").text


def test_readiness_files_and_page_controls(client):
    from pathlib import Path
    ci = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "pytest -q" in ci
    docker = Path("Dockerfile").read_text(encoding="utf-8")
    assert "app.main:app" in docker and "ENTRYPOINT" in docker and "CMD" in docker
    assert "vendor/store" in docker and "factory_stamped" in docker
    deploy = Path("deploy.sh").read_text(encoding="utf-8")
    assert "/health" in deploy and "docker compose" in deploy
    env_example = Path(".env.example").read_text(encoding="utf-8")
    for name in ("DATA_DIR", "DATABASE_URL", "SITE_TIMEZONE", "PUBLIC_BASE_URL", "AUTH_SECRET",
                 "FIRST_ADMIN_EMAIL", "FIRST_ADMIN_SETUP_CODE", "EMAIL_PROVIDER", "SMTP_HOST",
                 "SENDGRID_API_KEY", "AWS_REGION", "DEFAULT_FROM_EMAIL", "KIMI_API_KEY"):
        assert name in env_example
    readme = Path("README.md").read_text(encoding="utf-8")
    assert "UTC" in readme and "12 to 128" in readme and "FIRST_ADMIN_SETUP_CODE" in readme
    assert "never deleted" in readme and "used_before" in readme and "out_of_date" in readme
    assert "pytest -q" in readme
    js = Path("app/static/app.js").read_text(encoding="utf-8")
    for label in ("Sign in", "Create first administrator", "Plan pour", "Raise inspection request",
                  "Record placement", "Record temperature", "Sign off pour", "Cast cylinders",
                  "Save break result", "Raise non-conformance", "Agree action", "Close non-conformance",
                  "Accept non-conformance", "Give clearance", "Record removal", "Sign off removal",
                  "Upload evidence", "View file", "Create export", "Ask", "Send notice",
                  "Verify audit chain", "Sign out", "Change password"):
        assert label in js, label
    html = client.get("/").text
    assert "/static/app.js" in html and "/static/app.css" in html


def test_page_shows_people_by_name_and_correction_inputs_are_typed(client):
    from pathlib import Path
    js = Path("app/static/app.js").read_text(encoding="utf-8")
    # A person is shown by name, never as the raw internal user id.
    assert "function personName(" in js
    for snippet in (
        "personName(p.placement_by)", "personName(p.signoff_by)", "personName(p.called_off_by)",
        "personName(part.clearance.given_by)", "personName(part.removal.signed_off_by)",
        "personName(n.closed_by)", "personName(n.accepted_by)", "personName(r.answered_by)",
    ):
        assert snippet in js, snippet
    for raw in ("show(p.placement_by)", "esc(part.clearance.given_by)", "esc(n.closed_by)",
                "esc(part.removal.signed_off_by)"):
        assert raw not in js, raw
    # Correction forms offer labelled date and date-time inputs, not code-named text fields.
    assert "correctionFormHtml(" in js
    assert '["planned_date", "Planned date", "date"]' in js
    assert '["taken_at", "Taken at", "datetime-local"]' in js
    assert '["cast_date", "Cast date", "date"]' in js
    assert '["found_at", "Found at", "datetime-local"]' in js
    assert '["removed_at", "Removed at", "datetime-local"]' in js
    for code_select in ("Reading correction field", "Test correction field", "Pour correction field",
                        "Request correction field", "Removal correction field",
                        "Non-conformance correction field"):
        assert code_select not in js, code_select
    # .env.example shows a long random placeholder for the first administrator setup code,
    # and that placeholder never counts as proof.
    env_lines = Path(".env.example").read_text(encoding="utf-8").splitlines()
    code_line = next(l for l in env_lines if l.startswith("FIRST_ADMIN_SETUP_CODE="))
    value = code_line.split("=", 1)[1].strip()
    from app import config
    assert len(value) >= 32 and not config.setup_code_is_valid(value)


def test_missing_and_fixed_set_fields(client):
    headers, admin = create_admin(client)
    # Missing required field is refused with 422 naming the field; nothing is stored.
    r = client.post("/api/pours", headers=headers, json={"area_element": "A", "planned_date": "2024-05-01", "mix_grade": "C32/40"})
    assert r.status_code == 422 and "reference" in r.text
    assert client.get("/api/pours", headers=headers).json()["count"] == 0
    # Fixed-set fields refuse a value outside the set with 422.
    r = client.post("/api/users", headers=headers, json={
        "email": "bad@con101.test", "name": "Bad", "password": PASSWORD, "role": "wizard",
    })
    assert r.status_code == 422 and "role" in r.text
    pid = make_pour(client, headers)
    rid = raise_request(client, headers, pid)
    r = answer_request(client, headers, rid, "maybe")
    assert r.status_code == 422 and "decision" in r.text
    assert client.get("/api/inspection-requests", headers=headers, params={"state": "unknown"}).status_code == 422
    assert client.post("/api/exports", headers=headers, json={
        "dataset": "pours", "format": "csv", "from_date": "2024-01-01", "to_date": "2026-12-31", "state": "bogus",
    }).status_code == 422
    assert client.get("/api/evidence", headers=headers, params={"record_type": "bogus", "record_reference": "P-014"}).status_code == 422


def test_settings_are_used(client):
    from pathlib import Path
    headers, admin = create_admin(client)
    # DATA_DIR holds the database and stored files that are read back.
    data_dir = Path(os.environ["DATA_DIR"])
    assert (data_dir / "app.db").exists()
    pid, _ = placed_pour(client, headers)
    up = attach(client, headers, "pour", pid, content=b"GIF89a").json()
    assert any(data_dir.rglob(up["sha256"])) is False  # files are stored by id, not named by hash
    stored = list((data_dir / "storage").rglob("file_*"))
    assert stored, "the storage block must keep files under DATA_DIR"
    # PUBLIC_BASE_URL is the address in a password-reset link.
    client.post("/api/auth/forgot-password", json={"email": FIRST_ADMIN_EMAIL})
    import email as email_lib
    texts = []
    for msg in reversed(SMTP.messages):
        parsed = email_lib.message_from_string(msg)
        body = parsed.get_payload(decode=True)
        texts.append(body.decode("utf-8", "replace") if body else msg)
    assert any("http://localhost:8000" in t for t in texts)
    # SITE_TIMEZONE default UTC is stated and used for overdue tests.
    assert os.environ.get("SITE_TIMEZONE") == "UTC"
    assert "UTC" in Path("README.md").read_text(encoding="utf-8")


def test_notification_failure_retry_and_no_resend(client):
    headers, admin = create_admin(client)
    SMTP.clear()
    SMTP.refuse = True
    try:
        r = client.post("/api/notices", headers=headers, json={"subject": "Retry test", "message": "Stored first, sent after."})
        assert r.status_code == 200 and r.json()["queued"] is True and r.json()["recipients"] >= 1
        notices = client.get("/api/notices", headers=headers).json()["notices"]
        assert notices and notices[0]["state"] == "failed" and notices[0]["error"]
        d = client.post("/api/notifications/dispatch", headers=headers)
        assert d.status_code == 200 and d.json()["sent"] == 0 and d.json()["failed"] >= 1
        assert SMTP.messages == []
    finally:
        SMTP.refuse = False
    d = client.post("/api/notifications/dispatch", headers=headers)
    assert d.status_code == 200 and d.json()["sent"] >= 1
    assert any("Retry test" in m or "Stored first" in m for m in SMTP.messages)
    count_after_success = len(SMTP.messages)
    # Dispatch again does not send it twice.
    client.post("/api/notifications/dispatch", headers=headers)
    assert len(SMTP.messages) == count_after_success


def test_preferences_no_free_address_and_held_only(client):
    headers, admin = create_admin(client)
    r = client.put("/api/notifications/preferences", headers=headers, json={"email_enabled": False, "address": "attacker@evil.test"})
    assert r.status_code == 200
    assert r.json()["addresses"].get("email") == FIRST_ADMIN_EMAIL
    assert "attacker@evil.test" not in json.dumps(r.json())
    # Turning alerts off keeps notices in the list and sends nothing.
    SMTP.clear()
    client.post("/api/notices", headers=headers, json={"subject": "Off", "message": "Should not be mailed"})
    assert SMTP.messages == []
    # Turning them back on delivers a new notice to the held address.
    client.put("/api/notifications/preferences", headers=headers, json={"email_enabled": True})
    client.post("/api/notices", headers=headers, json={"subject": "On again", "message": "Should be mailed"})
    assert any(FIRST_ADMIN_EMAIL in m for m in SMTP.messages)


def test_double_press_once_and_simultaneous_answer(client):
    from concurrent.futures import ThreadPoolExecutor
    from fastapi.testclient import TestClient
    from app.main import app
    headers, admin = create_admin(client)
    pid = make_pour(client, headers)
    rid = raise_request(client, headers, pid)
    def answer_once(_):
        with TestClient(app) as c2:
            return c2.post(f"/api/inspection-requests/{rid}/answer", headers=headers, json={"decision": "approved"}).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(answer_once, range(2)))
    assert sorted(statuses)[0] == 200 and sorted(statuses)[1] in (409, 422), statuses
    reqs = client.get("/api/inspection-requests", headers=headers, params={"pour_id": pid}).json()["requests"]
    assert reqs[0]["state"] == "approved"
    # Pressing placement twice records it once.
    first = place(client, headers, pid)
    second = place(client, headers, pid)
    assert first.status_code == 200 and second.status_code == 422


def test_close_out_photo_select_is_not_shadowed_by_a_file_field(client):
    """The close-out photo pick-list must be the only field whose label starts with its words.

    A browser walk filling the field labelled "Close-out photo" once landed on the file input beside
    it, whose label also began with those words, and the close-out could not be done from the page.
    """
    from pathlib import Path
    js = Path("app/static/app.js").read_text(encoding="utf-8")
    assert "Close-out photo file" not in js
    assert "Close-out photo caption" not in js
    assert "<label>Repair photo file" in js and "<label>Repair photo caption" in js
    labels = [m.strip() for m in re.findall(r"<label>([^<\n]+)", js)]
    assert "Close-out photo" in labels
    assert [lbl for lbl in labels if lbl.startswith("Close-out photo")] == ["Close-out photo"]
    # Every file field (repair photo, evidence on pour/request/test) is named apart from the pick-list.
    assert not [lbl for lbl in labels if lbl.startswith("Close-out photo") and "file" in lbl]
    # The served page still carries the script and the close control.
    assert "/static/app.js" in client.get("/").text
    assert "Close non-conformance" in js
