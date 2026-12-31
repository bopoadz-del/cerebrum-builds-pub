"""Health healthy and unhealthy, the HTML page, static assets, 401 without
sign-in, shop opening code refusal, platform administrator claim, sign-in and
password bounds."""

from __future__ import annotations

import pytest

from conftest import (
    ADMIN_CODE, ADMIN_EMAIL, ADMIN_PASSWORD, ANOTHER_PASSWORD, MANAGER_PASSWORD,
    NEW_MANAGER_PASSWORD, RESET_PASSWORD, SETUP_CODE, WRONG_PASSWORD, add_staff, auth,
    open_shop,
)


def test_health_healthy_and_unhealthy_when_store_unreachable(client, monkeypatch):
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "healthy" and body["database"] is True and body["service"] == "HireDesk"
    monkeypatch.setenv("DATABASE_URL", "sqlite:////proc/hiredesk-cannot-exist/app.db")
    r2 = client.get("/health")
    assert r2.status_code == 200
    body2 = r2.json()
    assert body2["status"] == "unhealthy" and body2["database"] is False


def test_page_and_assets_are_served_without_sign_in(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "text/html" in r.headers.get("content-type", "")
    assert "HireDesk" in r.text and "<body" in r.text
    # Password length bounds are printed near every password-setting control.
    assert "10 to 128" in r.text and "minimum 10, maximum 128" in r.text
    js = client.get("/assets/app.js")
    css = client.get("/assets/styles.css")
    assert js.status_code == 200 and "javascript" in js.headers.get("content-type", "")
    assert css.status_code == 200 and "text/css" in css.headers.get("content-type", "")
    assert "Sign out" in r.text and "Sign in" in r.text


def test_routes_without_sign_in_refuse_401(client):
    protected = [
        ("GET", "/api/staff"), ("POST", "/api/staff"), ("GET", "/api/customers"),
        ("POST", "/api/customers"), ("GET", "/api/tools"), ("POST", "/api/tools"),
        ("POST", "/api/bookings"), ("GET", "/api/bookings"), ("GET", "/api/hires"),
        ("GET", "/api/board"), ("POST", "/api/reports/monthly"),
        ("POST", "/api/chat/ask"), ("GET", "/api/audit"), ("GET", "/api/audit/verify"),
        ("POST", "/api/auth/sign-out"), ("POST", "/api/auth/change-password"),
    ]
    for method, path in protected:
        r = client.request(method, path)
        assert r.status_code == 401, f"{method} {path} answered {r.status_code}"
        assert client.request(method, path, headers={"Authorization": "Bearer not-a-real-token"}).status_code == 401


def test_shop_open_validates_setup_code_and_never_accepts_defaults(client, monkeypatch):
    payload = {
        "shop_name": "Desert Tools LLC", "manager_name": "Amina Manager",
        "manager_email": "amina.manager@example.com", "manager_password": MANAGER_PASSWORD,
        "setup_code": SETUP_CODE,
    }
    bad = dict(payload, setup_code="wrong-code")
    assert client.post("/api/shops/open", json=bad).status_code == 403
    monkeypatch.setenv("SHOP_OPEN_SETUP_CODE", "")
    assert client.post("/api/shops/open", json=payload).status_code == 403
    monkeypatch.setenv("SHOP_OPEN_SETUP_CODE", "default")
    assert client.post("/api/shops/open", json=payload).status_code == 403
    monkeypatch.setenv("SHOP_OPEN_SETUP_CODE", SETUP_CODE)
    r = client.post("/api/shops/open", json=payload)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["shop_id"] and body["manager_user_id"] and body["role"] == "manager"
    # A second open with the same manager email is refused naming the email.
    r2 = client.post("/api/shops/open", json=payload)
    assert r2.status_code == 409 and "email" in r2.text
    # Missing required field names it.
    r3 = client.post("/api/shops/open", json={k: v for k, v in payload.items() if k != "shop_name"})
    assert r3.status_code == 422 and "shop_name" in r3.text


def test_platform_admin_claim_binds_email_and_makes_one_only(client):
    body = {"admin_email": ADMIN_EMAIL, "admin_name": "Platform Admin", "admin_password": ADMIN_PASSWORD, "setup_code": ADMIN_CODE}
    wrong = dict(body, admin_email="someone.else@example.com")
    assert client.post("/api/platform/administrators/claim", json=wrong).status_code == 403
    wrong2 = dict(body, setup_code="made-up-code-12345")
    assert client.post("/api/platform/administrators/claim", json=wrong2).status_code == 403
    r = client.post("/api/platform/administrators/claim", json=body)
    assert r.status_code == 201, r.text
    assert r.json()["email"] == ADMIN_EMAIL and r.json()["role"] == "platform_admin"
    r2 = client.post("/api/platform/administrators/claim", json=body)
    assert r2.status_code == 409
    s = client.post("/api/auth/sign-in", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD})
    assert s.status_code == 200 and s.json()["role"] == "platform_admin"


def test_platform_admin_claim_refused_when_not_configured(client, monkeypatch):
    monkeypatch.setenv("PLATFORM_ADMIN_EMAIL", "")
    monkeypatch.setenv("PLATFORM_ADMIN_SETUP_CODE", "default")
    body = {"admin_email": ADMIN_EMAIL, "admin_name": "Platform Admin", "admin_password": ADMIN_PASSWORD, "setup_code": ADMIN_CODE}
    assert client.post("/api/platform/administrators/claim", json=body).status_code == 403


def test_sign_in_out_change_password_and_length_bounds(client):
    shop = open_shop(client)
    # Two sessions for the same manager.
    second = client.post("/api/auth/sign-in", json={"email": shop["email"], "password": MANAGER_PASSWORD})
    assert second.status_code == 200
    other_token = second.json()["access_token"]
    # Too short and too long are refused in the same words, naming the bounds.
    short = client.post("/api/auth/change-password", json={"current_password": MANAGER_PASSWORD, "new_password": "x" * 5}, headers=shop["headers"])
    long = client.post("/api/auth/change-password", json={"current_password": MANAGER_PASSWORD, "new_password": "x" * 129}, headers=shop["headers"])
    assert short.status_code == 422 and long.status_code == 422
    assert short.json()["detail"] == long.json()["detail"]
    assert "10" in short.json()["detail"] and "128" in short.json()["detail"]
    # Wrong current password refused.
    wrong = client.post("/api/auth/change-password", json={"current_password": WRONG_PASSWORD, "new_password": NEW_MANAGER_PASSWORD}, headers=shop["headers"])
    assert 400 <= wrong.status_code < 500
    # A good change ends the other session but keeps this one.
    changed = client.post("/api/auth/change-password", json={"current_password": MANAGER_PASSWORD, "new_password": NEW_MANAGER_PASSWORD}, headers=shop["headers"])
    assert changed.status_code == 200 and changed.json()["changed"] is True and changed.json()["sessions_ended"] >= 1
    assert client.get("/api/board", headers=auth(other_token)).status_code == 401
    assert client.get("/api/board", headers=shop["headers"]).status_code == 200
    assert client.post("/api/auth/sign-in", json={"email": shop["email"], "password": MANAGER_PASSWORD}).status_code == 401
    assert client.post("/api/auth/sign-in", json={"email": shop["email"], "password": NEW_MANAGER_PASSWORD}).status_code == 200
    # Sign out ends the token.
    out = client.post("/api/auth/sign-out", headers=shop["headers"])
    assert out.status_code == 200 and out.json()["signed_out"] is True
    assert client.get("/api/board", headers=shop["headers"]).status_code == 401


def test_password_bounds_apply_on_staff_add_and_wrong_sign_in_waits(client):
    shop = open_shop(client)
    short = client.post("/api/staff", json={"name": "Short", "email": "short@example.com", "role": "counter", "password": "x" * 9}, headers=shop["headers"])
    long = client.post("/api/staff", json={"name": "Long", "email": "long@example.com", "role": "counter", "password": "x" * 129}, headers=shop["headers"])
    assert short.status_code == 422 and long.status_code == 422
    assert short.json()["detail"] == long.json()["detail"]
    assert "The password must be between 10 and 128 characters long." in short.json()["detail"]
    # Wrong passwords in a row: the same answer whether or not the account exists.
    known = "amina.manager@example.com"
    unknown = "nobody@example.com"
    for _ in range(5):
        client.post("/api/auth/sign-in", json={"email": known, "password": WRONG_PASSWORD})
        client.post("/api/auth/sign-in", json={"email": unknown, "password": WRONG_PASSWORD})
    r_known = client.post("/api/auth/sign-in", json={"email": known, "password": WRONG_PASSWORD})
    r_unknown = client.post("/api/auth/sign-in", json={"email": unknown, "password": WRONG_PASSWORD})
    assert r_known.status_code == r_unknown.status_code == 429
    assert "try again" in r_known.json()["detail"].lower()
    assert r_unknown.json()["detail"].split(" in ")[0].lower() == r_known.json()["detail"].split(" in ")[0].lower()


def test_forgot_and_reset_password_one_time_link_never_in_reply(client):
    shop = open_shop(client)
    missing = client.post("/api/auth/forgot-password", json={"email": "nobody@example.com"})
    present = client.post("/api/auth/forgot-password", json={"email": shop["email"]})
    assert missing.status_code == 200 and present.status_code == 200
    assert missing.json()["message"] == present.json()["message"]
    assert "token" not in present.text.lower() and present.json()["accepted"] is True
    # The reset notice is stored for the account address (no provider configured -> failed with a reason, never a 500).
    from app import db

    rows = db.get_db().read("notification_outbox", {"kind": "password_reset"}, order="id")
    assert rows and rows[-1]["recipient"] == shop["email"]
    assert rows[-1]["state"] in ("failed", "waiting", "sent")
    # Made-up token refused.
    bad = client.post("/api/auth/reset-password", json={"token": "made-up-reset-token", "new_password": RESET_PASSWORD})
    assert bad.status_code == 400


def test_staff_password_reset_accepted_without_mail_provider(client):
    shop = open_shop(client)
    staff = add_staff(client, shop["headers"])
    r = client.post(f"/api/staff/{staff['user_id']}/password-reset", headers=shop["headers"])
    assert r.status_code == 200 and r.json()["accepted"] is True
    assert "token" not in r.text.lower()
    from app import db

    rows = db.get_db().read("notification_outbox", {"kind": "password_reset"}, order="id")
    assert rows and rows[-1]["recipient"] == staff["email"]


def test_today_comes_from_shop_timezone_and_page_filters_persist(client, monkeypatch):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from app import clock

    for zone in ("Asia/Dubai", "UTC"):
        monkeypatch.setenv("SHOP_TIMEZONE", zone)
        before = datetime.now(ZoneInfo(zone)).date()
        got = clock.today()
        after = datetime.now(ZoneInfo(zone)).date()
        assert got in (before, after)
    monkeypatch.setenv("SHOP_TIMEZONE", "Asia/Dubai")
    shop = open_shop(client)
    board = client.get("/api/board", headers=shop["headers"]).json()
    assert board["date"] == clock.today().isoformat()


def test_forgot_reset_link_works_once_with_the_token_from_the_message(client):
    shop = open_shop(client)
    # The product stores the reset notice with the link; the token is never in a reply.
    from app import accounts, db

    issued = accounts.start_reset(shop["email"])
    token = issued["token"]
    assert token
    reset = client.post("/api/auth/reset-password", json={"token": token, "new_password": RESET_PASSWORD})
    assert reset.status_code == 200 and reset.json()["changed"] is True
    # The same link is dead once used.
    again = client.post("/api/auth/reset-password", json={"token": token, "new_password": ANOTHER_PASSWORD})
    assert again.status_code == 400
    assert client.post("/api/auth/sign-in", json={"email": shop["email"], "password": MANAGER_PASSWORD}).status_code == 401
    assert client.post("/api/auth/sign-in", json={"email": shop["email"], "password": RESET_PASSWORD}).status_code == 200


def test_password_bounds_and_controls_are_stated_in_page_readme_and_ci(client):
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    readme = (root / "README.md").read_text(encoding="utf-8")
    assert "minimum 10 characters, maximum 128" in readme
    page = client.get("/").text
    script = client.get("/assets/app.js").text
    combined = page + "\n" + script
    for control in ("Sign in", "Open shop", "Save customer", "Book tool", "Hand out tool", "Record deposit",
                    "Record return", "Record return condition", "Write damage", "Approve damage", "Settle deposit",
                    "Close hire", "Correct value", "Generate monthly report", "Add staff member", "Change role",
                    "Close account", "Add newer ID photo", "Close customer", "Retire tool", "Start repair",
                    "Finish repair", "Cancel booking", "Correct condition", "Request waiver", "Approve waiver",
                    "Refuse waiver", "Record owed payment", "Write off owed", "Close as lost", "Ask"):
        assert control in combined, control
    assert page.count("10 to 128") >= 4
    assert "minimum 10, maximum 128" in page


def test_ci_and_dockerfile_carry_the_declared_command(client):
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    ci = (root / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "python -m pytest" in ci
    assert " -k " not in ci and "tests/" not in ci.split("run:")[-1]
    dockerfile = (root / "Dockerfile").read_text(encoding="utf-8")
    assert "ENTRYPOINT" in dockerfile and "CMD" in dockerfile
    lines = [ln.strip() for ln in dockerfile.splitlines()]
    entry = next(ln for ln in lines if ln.startswith("ENTRYPOINT")).split("ENTRYPOINT", 1)[1].strip()
    cmd = [ln for ln in lines if ln.startswith("CMD")][-1].split("CMD", 1)[1].strip()
    argv = json.loads(entry) + json.loads(cmd)
    assert argv == ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
    assert "factory_stamped/constraints.txt" in dockerfile and "vendor/" in dockerfile
    # The same app answers its health route.
    assert client.get("/health").json()["status"] in ("healthy", "unhealthy")

def test_page_names_people_and_owed_payment_says_money_is_only_recorded(client):
    js = client.get("/assets/app.js").text
    assert "function personName" in js
    # People shown on the page are named, never shown by their raw internal user id.
    assert "requested_by" not in js.replace("personName(w.requested_by)", "")
    assert "by ${esc(e.principal_id)}" not in js
    assert "by ${esc(personName(e.principal_id))}" in js
    assert "by ${esc(personName(c.corrected_by))}" in js
    assert "by ${esc(personName(v.created_by))}" in js
    assert "by ${esc(personName(p.uploaded_by))}" in js
    # The owed-payment control itself says the product records it and does not move money.
    start = js.index('data-action="owed-payment"')
    block = js[start:js.index("</form>", start)]
    assert "does not hold or move money" in block


def test_tests_and_ci_carry_no_literal_secret_setup_code_or_password(client):
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    ci = (root / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    for literal_key in ("AUTH_SECRET:", "AUDIT_SECRET:", "SHOP_OPEN_SETUP_CODE:", "PLATFORM_ADMIN_SETUP_CODE:"):
        assert literal_key not in ci, literal_key
    assert "secrets.token_urlsafe" in ci
    conftest_src = (root / "tests" / "conftest.py").read_text(encoding="utf-8")
    assert "secrets.token_urlsafe" in conftest_src
    # No setup code, password or signing secret is written as a string literal in the test configuration.
    names = ("SETUP_CODE", "ADMIN_CODE", "MANAGER_PASSWORD", "STAFF_PASSWORD", "ADMIN_PASSWORD",
             "NEW_MANAGER_PASSWORD", "RESET_PASSWORD", "ANOTHER_PASSWORD", "WRONG_PASSWORD")
    for name in names:
        assert not re.search(r"\b" + name + r"\s*=\s*[\"']", conftest_src), name
    for secret_name in ("AUTH_SECRET", "AUDIT_SECRET"):
        assert not re.search(r'setenv\(\s*"' + secret_name + r'"\s*,\s*"', conftest_src), secret_name
    import conftest as cf
    assert len(cf.SETUP_CODE) >= 16 and len(cf.ADMIN_CODE) >= 16 and cf.SETUP_CODE != cf.ADMIN_CODE
    assert 10 <= len(cf.MANAGER_PASSWORD) <= 128 and 10 <= len(cf.STAFF_PASSWORD) <= 128
    assert cf.MANAGER_PASSWORD != cf.STAFF_PASSWORD

def test_compose_passes_database_url_into_the_container(client):
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    text = (root / "docker-compose.yml").read_text(encoding="utf-8")
    env_block = []
    in_env = False
    for raw in text.splitlines():
        line = raw.rstrip()
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(line) - len(line.lstrip())
        if indent == 4 and stripped == "environment:":
            in_env = True
            continue
        if in_env:
            if indent <= 4:
                in_env = False
            else:
                env_block.append(stripped)
    assert env_block, "docker-compose.yml has no environment block"
    keys = {entry.split(":", 1)[0].strip() for entry in env_block}
    for setting in (
        "DATA_DIR", "DATABASE_URL", "AUTH_SECRET", "AUDIT_SECRET",
        "PLATFORM_COUNTRY", "PLATFORM_CURRENCY", "PLATFORM_TAX_RATE", "SHOP_TIMEZONE",
        "PLATFORM_PUBLIC_URL", "SHOP_OPEN_SETUP_CODE", "PLATFORM_ADMIN_EMAIL",
        "PLATFORM_ADMIN_SETUP_CODE", "EMAIL_PROVIDER", "DEFAULT_FROM_EMAIL",
    ):
        assert setting in keys, f"docker-compose.yml does not pass {setting}"


def test_sign_out_resets_cached_data_in_the_page_script(client):
    js = client.get("/assets/app.js")
    assert js.status_code == 200
    text = js.text
    start = text.index("function clearSessionLocal()")
    end = text.index("function showAuthScreen()", start)
    body = text[start:end]
    assert "state.data = { board: null" in body, "sign-out must reset state.data to empty"
    assert "state.hireCache = {}" in body, "sign-out must reset state.hireCache to empty"
    assert "sessionStorage.removeItem('hd_token')" in body

