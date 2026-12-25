"""Sign-in, password limits, reset, renter accounts and access control over the whole route map."""

from __future__ import annotations

import os
import re
import time

import pytest

from conftest import OWNER_EMAIL, OWNER_PASSWORD, SINK, mail_text, wait_for_mail, wait_until

PROTECTED_ROUTES = [
    ("GET", "/auth/me"), ("PATCH", "/auth/me"), ("POST", "/auth/change-password"),
    ("POST", "/renters"), ("GET", "/renters"), ("PATCH", "/renters/made-up-id"),
    ("POST", "/auth/close-account"), ("PUT", "/business-profile"),
    ("POST", "/machines"), ("GET", "/machines"), ("GET", "/machines/1"), ("PATCH", "/machines/1"),
    ("POST", "/machines/1/retire"), ("DELETE", "/machines/1"), ("POST", "/machines/1/locations"),
    ("GET", "/machines/1/locations"), ("GET", "/machines/1/location"),
    ("POST", "/locations/1/corrections"), ("POST", "/machines/1/corrections"), ("GET", "/machines/1/history"),
    ("POST", "/maintenance-schedules"), ("GET", "/maintenance-schedules"),
    ("PATCH", "/maintenance-schedules/1"), ("DELETE", "/maintenance-schedules/1"),
    ("GET", "/maintenance/due"), ("POST", "/maintenance-services"),
    ("POST", "/maintenance-services/1/corrections"),
    ("POST", "/bookings"), ("GET", "/bookings"), ("GET", "/bookings/1"),
    ("POST", "/bookings/1/depart"), ("POST", "/bookings/1/cancel"), ("POST", "/bookings/1/check-in"),
    ("POST", "/bookings/1/close"), ("POST", "/bookings/1/overdue-notice"),
    ("POST", "/bookings/1/corrections"), ("GET", "/bookings/1/history"),
    ("POST", "/bookings/1/disputes"), ("POST", "/disputes/1/decide"),
    ("POST", "/contracts"), ("GET", "/contracts"), ("GET", "/contracts/1"), ("PATCH", "/contracts/1"),
    ("POST", "/contracts/1/withdraw"), ("POST", "/contracts/1/accept"), ("POST", "/contracts/1/refuse"),
    ("POST", "/contracts/1/counter"), ("POST", "/contracts/1/close"),
    ("POST", "/contracts/1/corrections"), ("GET", "/contracts/1/history"),
    ("POST", "/rates"), ("GET", "/rates"), ("GET", "/rates/current"), ("POST", "/rates/1/supersede"),
    ("POST", "/invoices"), ("GET", "/invoices"), ("GET", "/invoices/1"), ("GET", "/invoices/1/pdf"),
    ("POST", "/invoices/1/cancel"), ("POST", "/invoices/1/credit"), ("POST", "/invoices/1/corrections"),
    ("GET", "/invoices/1/history"), ("POST", "/invoices/1/payments"), ("POST", "/payments/1/corrections"),
    ("POST", "/invoices/1/refunds"), ("GET", "/invoices/1/payments"), ("GET", "/invoices/1/balance"),
    ("POST", "/notifications/test"), ("GET", "/notifications"), ("POST", "/notifications/abc/read"),
    ("POST", "/chat/ask"), ("POST", "/chat/reindex"), ("GET", "/audit/verify"),
]


def test_prototype_page_health_and_401_for_every_protected_route(app_client):
    page = app_client.get("/")
    assert page.status_code == 200
    assert "text/html" in page.headers.get("content-type", "")
    assert "Fleet101" in page.text and "<body" in page.text
    # no record is embedded in the page
    assert "access_token" not in page.text.split("const state")[0]

    setup = app_client.get("/auth/setup")
    assert setup.status_code == 200
    assert set(setup.json()) == {"registration_open", "admin_configured"}

    health = app_client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "healthy" and health.json()["database"] is True

    for method, path in PROTECTED_ROUTES:
        r = app_client.request(method, path, token=None)
        assert r.status_code == 401, f"{method} {path} answered {r.status_code} without sign-in: {r.text}"


def test_register_login_profile_password_limits_and_reset(app_client, owner):
    # setup state after the owner exists
    setup = app_client.get("/auth/setup").json()
    assert setup == {"registration_open": False, "admin_configured": True}

    # registration is only for the email the setting names, and only once
    bad_email = app_client.post("/auth/register", body={"email": "someone@else.example", "password": "Str0ngPass!23", "name": "X"})
    assert bad_email.status_code == 403 and "FLEET101_FIRST_ADMIN_EMAIL" in bad_email.text
    again = app_client.post("/auth/register", body={"email": OWNER_EMAIL, "password": "Str0ngPass!23", "name": "X"})
    assert again.status_code in (403, 409)

    # password limits refused in words at both ends
    short = app_client.post("/renters", owner["token"], body={
        "email": "short@example.com", "password": "short11char", "name": "S", "company_name": "C",
        "phone": "1", "address": "A"})
    assert short.status_code == 422 and short.json().get("field") == "password"
    assert "12" in short.text and "short" in short.text.lower()
    long_pw = "A" * 129
    longr = app_client.post("/renters", owner["token"], body={
        "email": "long@example.com", "password": long_pw, "name": "L", "company_name": "C",
        "phone": "1", "address": "A"})
    assert longr.status_code == 422 and longr.json().get("field") == "password"
    assert "128" in longr.text and "long" in longr.text.lower()

    # a long-but-allowed password inside 12 to 128 characters is accepted and signs in
    long_ok = "L0ngPassword!" + "a" * 87  # 100 characters
    assert len(long_ok) == 100
    created_long = app_client.post("/renters", owner["token"], body={
        "email": "longok@example.com", "password": long_ok, "name": "Longy", "company_name": "Long Co",
        "phone": "1", "address": "A"})
    assert created_long.status_code == 200, created_long.text
    assert app_client.post("/auth/login", body={"email": "longok@example.com", "password": long_ok}).status_code == 200

    # sign-in refusals: wrong password and made-up bearer tokens (no fixed token or password is accepted)
    wrong_login = app_client.post("/auth/login", body={"email": OWNER_EMAIL, "password": "WrongPass!2345"})
    assert wrong_login.status_code == 401
    for made_up_token in ("made-up-token", "test-token", "changeme", "admin", "fleet101-secret"):
        assert app_client.get("/auth/me", made_up_token).status_code == 401, made_up_token
    missing = app_client.post("/auth/login", body={"email": OWNER_EMAIL})
    assert missing.status_code == 422 and missing.json().get("field") == "password"

    # profile read and patch
    me = app_client.get("/auth/me", owner["token"])
    assert me.status_code == 200
    assert me.json()["role"] == "owner" and me.json()["customer_id"] == owner["tenant"]
    patched = app_client.patch("/auth/me", owner["token"], body={
        "name": "Owner One", "phone": "+61290000000", "address": "1 George St, Sydney NSW 2000"})
    assert patched.status_code == 200 and patched.json()["phone"] == "+61290000000"
    me2 = app_client.get("/auth/me", owner["token"]).json()
    assert me2["address"] == "1 George St, Sydney NSW 2000"

    # business profile
    profile = app_client.put("/business-profile", owner["token"], body={
        "company_name": "Fleet101 Hire Pty Ltd", "abn": "12345678901",
        "address": "1 George St, Sydney NSW 2000", "email": "owner@fleet101.example", "phone": "+61290000000"})
    assert profile.status_code == 200 and profile.json()["company_name"] == "Fleet101 Hire Pty Ltd"

    # change password ends other sessions
    second_login = app_client.post("/auth/login", body={"email": OWNER_EMAIL, "password": OWNER_PASSWORD})
    assert second_login.status_code == 200
    other_token = second_login.json()["access_token"]
    assert app_client.get("/auth/me", other_token).status_code == 200
    bad_old = app_client.post("/auth/change-password", owner["token"], body={
        "old_password": "WrongPresent!23", "new_password": "NewStr0ngPass!24"})
    assert bad_old.status_code in (403, 422)
    too_short = app_client.post("/auth/change-password", owner["token"], body={
        "old_password": OWNER_PASSWORD, "new_password": "short11char"})
    assert too_short.status_code == 422 and too_short.json().get("field") == "new_password"
    too_long = app_client.post("/auth/change-password", owner["token"], body={
        "old_password": OWNER_PASSWORD, "new_password": "B" * 129})
    assert too_long.status_code == 422 and too_long.json().get("field") == "new_password"
    changed = app_client.post("/auth/change-password", owner["token"], body={
        "old_password": OWNER_PASSWORD, "new_password": "NewStr0ngPass!24"})
    assert changed.status_code == 200 and changed.json()["changed"] is True
    assert changed.json()["ended_sessions"] >= 1
    assert app_client.get("/auth/me", other_token).status_code == 401  # other session ended
    assert app_client.get("/auth/me", owner["token"]).status_code == 200  # this session stays
    assert app_client.post("/auth/login", body={"email": OWNER_EMAIL, "password": OWNER_PASSWORD}).status_code == 401
    new_login = app_client.post("/auth/login", body={"email": OWNER_EMAIL, "password": "NewStr0ngPass!24"})
    assert new_login.status_code == 200
    new_token = new_login.json()["access_token"]

    # password reset: link arrives at the held email, token never in the reply
    SINK.mailbox.clear()
    started = app_client.post("/auth/start-reset", body={"email": OWNER_EMAIL})
    assert started.status_code == 200 and started.json()["sent"] is True
    assert "token" not in started.json()
    msg = wait_for_mail(lambda m: "Reset your Fleet101 password" in m["raw"] and OWNER_EMAIL in ",".join(m["to"]))
    assert msg is not None, "reset email was not delivered to the local sink"
    body = mail_text(msg)
    match = re.search(r"token=([A-Za-z0-9_\-]+)", body)
    assert match, body[:500]
    token = match.group(1)

    made_up = app_client.post("/auth/finish-reset", body={"token": "made-up-reset-token-123", "new_password": "ResetStr0ng!23"})
    assert made_up.status_code == 422 and made_up.json().get("field") == "token"
    short_reset = app_client.post("/auth/finish-reset", body={"token": token, "new_password": "short11char"})
    assert short_reset.status_code == 422 and short_reset.json().get("field") == "new_password"
    finished = app_client.post("/auth/finish-reset", body={"token": token, "new_password": "ResetStr0ng!23"})
    assert finished.status_code == 200 and finished.json()["changed"] is True
    assert app_client.post("/auth/login", body={"email": OWNER_EMAIL, "password": "NewStr0ngPass!24"}).status_code == 401
    assert app_client.post("/auth/login", body={"email": OWNER_EMAIL, "password": "ResetStr0ng!23"}).status_code == 200
    # token works once
    reused = app_client.post("/auth/finish-reset", body={"token": token, "new_password": "Another!Pass234"})
    assert reused.status_code == 422

    # unknown email gets the same reply and no email
    SINK.mailbox.clear()
    unknown = app_client.post("/auth/start-reset", body={"email": "nobody@example.com"})
    assert unknown.status_code == 200 and unknown.json()["sent"] is True
    time.sleep(0.3)
    assert not any("nobody@example.com" in ",".join(m["to"]) for m in SINK.mailbox.snapshot())


def test_registration_refused_when_first_admin_setting_is_unset(app_client, monkeypatch):
    monkeypatch.delenv("FLEET101_FIRST_ADMIN_EMAIL", raising=False)
    setup = app_client.get("/auth/setup").json()
    assert setup == {"registration_open": False, "admin_configured": False}
    r = app_client.post("/auth/register", body={"email": OWNER_EMAIL, "password": OWNER_PASSWORD, "name": "Owner One"})
    assert r.status_code == 403
    assert "FLEET101_FIRST_ADMIN_EMAIL" in r.text
    assert app_client.post("/auth/login", body={"email": OWNER_EMAIL, "password": OWNER_PASSWORD}).status_code == 401


def test_renters_roles_close_account_and_cross_renter_404(app_client, owner, add_renter):
    renter_a = add_renter("renter.a@example.com", name="Alice", company_name="Alice Hire")
    renter_b = add_renter("renter.b@example.com", name="Bob", company_name="Bob Plant")

    dup = app_client.post("/renters", owner["token"], body={
        "email": "renter.a@example.com", "password": "RenterPass!23", "name": "Dup", "company_name": "D",
        "phone": "1", "address": "A"})
    assert dup.status_code == 422 and dup.json().get("field") == "email"

    listed = app_client.get("/renters", owner["token"])
    assert listed.status_code == 200 and listed.json()["count"] == 2
    assert {r["id"] for r in listed.json()["renters"]} == {renter_a["id"], renter_b["id"]}
    assert app_client.get("/renters", renter_a["token"]).status_code == 403

    changed = app_client.patch("/renters/" + renter_a["id"], owner["token"], body={
        "name": "Alice", "company_name": "Alice Hire Pty", "phone": "+61290000001", "address": "2 George St"})
    assert changed.status_code == 200 and changed.json()["company_name"] == "Alice Hire Pty"

    # renter updates own details; cannot change email
    me = app_client.get("/auth/me", renter_a["token"]).json()
    assert me["role"] == "renter" and me["email"] == "renter.a@example.com"
    up = app_client.patch("/auth/me", renter_a["token"], body={"name": "Alice", "phone": "+61290000009", "address": "3 George St"})
    assert up.status_code == 200 and up.json()["phone"] == "+61290000009"
    email_try = app_client.patch("/auth/me", renter_a["token"], body={"email": "other@example.com"})
    assert email_try.status_code == 422 and email_try.json().get("field") == "email"

    # one customer's machine is invisible to another: a renter without a contract sees nothing (404)
    machine = app_client.post("/machines", owner["token"], body={
        "fleet_ref": "EX-03-001", "machine_class": "excavator", "size_tonnes": 3, "hour_meter": 100, "home_yard": "Yard"})
    assert machine.status_code == 200
    mid = machine.json()["id"]
    assert app_client.get(f"/machines/{mid}", renter_a["token"]).status_code == 404

    # give renter A a contract (rate + propose) so A can see the machine; B still sees 404
    rate = app_client.post("/rates", owner["token"], body={
        "machine_class": "excavator", "hourly_rate": 100, "daily_rate": 600, "weekly_rate": 3000, "effective_from": "2024-01-01"})
    assert rate.status_code == 200
    contract = app_client.post("/contracts", owner["token"], body={
        "contract_number": "C-ROLE-001", "renter_id": renter_a["id"], "machine_id": mid, "rate_basis": "daily",
        "hire_start": "2024-03-01", "hire_end": "2024-03-05", "site_name": "North Shore", "terms": "Dry hire."})
    assert contract.status_code == 200, contract.text
    cid = contract.json()["id"]
    assert app_client.get(f"/machines/{mid}", renter_a["token"]).status_code == 200
    assert app_client.get(f"/machines/{mid}", renter_b["token"]).status_code == 404
    assert app_client.get(f"/contracts/{cid}", renter_a["token"]).status_code == 200
    assert app_client.get(f"/contracts/{cid}", renter_b["token"]).status_code == 404
    assert app_client.get(f"/contracts/{cid}", owner["token"]).status_code == 200
    # renter lists see only their own
    assert app_client.get("/contracts", renter_b["token"]).json()["count"] == 0
    assert app_client.get("/contracts", renter_a["token"]).json()["count"] == 1

    # closing an account keeps the customer's records; the closed account cannot sign in
    closed = app_client.post("/auth/close-account", owner["token"], body={"user_id": renter_b["id"]})
    assert closed.status_code == 200 and closed.json()["blocked"] is True
    assert app_client.get("/auth/me", renter_b["token"]).status_code == 401
    assert app_client.post("/auth/login", body={"email": "renter.b@example.com", "password": "RenterPass!23"}).status_code == 403
    assert app_client.get("/renters", owner["token"]).json()["count"] == 2  # records kept
    # the last owner cannot be closed
    own_close = app_client.post("/auth/close-account", owner["token"], body={"user_id": owner["user_id"]})
    assert own_close.status_code == 403


def test_missing_required_field_and_fixed_set_refused_422_naming_field(app_client, owner):
    missing = app_client.post("/machines", owner["token"], body={"machine_class": "excavator", "size_tonnes": 5, "hour_meter": 10, "home_yard": "Yard"})
    assert missing.status_code == 422 and missing.json().get("field") == "fleet_ref"
    assert app_client.get("/machines", owner["token"]).json()["count"] == 0  # nothing stored

    bad_class = app_client.post("/machines", owner["token"], body={
        "fleet_ref": "X-1", "machine_class": "spaceship", "size_tonnes": 5, "hour_meter": 10, "home_yard": "Yard"})
    assert bad_class.status_code == 422 and bad_class.json().get("field") == "machine_class"
    assert "excavator" in bad_class.text
    bad_size = app_client.post("/machines", owner["token"], body={
        "fleet_ref": "X-2", "machine_class": "excavator", "size_tonnes": 6, "hour_meter": 10, "home_yard": "Yard"})
    assert bad_size.status_code == 422 and bad_size.json().get("field") == "size_tonnes"
    assert app_client.get("/machines", owner["token"]).json()["count"] == 0

    # fixed-set query parameter and body field refuse values outside the set
    bad_status = app_client.get("/machines?status=flying", owner["token"])
    assert bad_status.status_code == 422 and "status" in bad_status.text


def test_health_unhealthy_when_store_unreachable(app_client, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://nobody:nopass@127.0.0.1:1/unreachable")
    r = app_client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "unhealthy" and body["database"] is False
    monkeypatch.delenv("DATABASE_URL", raising=False)
    healthy = app_client.get("/health")
    assert healthy.json()["status"] == "healthy"


def test_project_carries_ci_dockerfile_settings_and_documented_limits():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    ci = (root / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "python -m pytest" in ci
    pytest_runs = [line.strip() for line in ci.splitlines() if "pytest" in line and "run" in line]
    assert pytest_runs and any(line.endswith("run: python -m pytest") for line in pytest_runs)
    # the test command selects nothing: no -k, no test id, no file or folder argument
    for line in pytest_runs:
        command = line.split("run:", 1)[1].strip()
        assert command == "python -m pytest", command
    assert "-c factory_stamped/constraints.txt" in ci and "-r requirements.txt" in ci

    docker = (root / "Dockerfile").read_text(encoding="utf-8")
    assert "pip install" in docker and "factory_stamped/constraints.txt" in docker and "requirements.txt" in docker
    assert 'ENTRYPOINT ["/usr/local/bin/docker-entrypoint.sh"]' in docker
    assert 'CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]' in docker
    assert "COPY factory_stamped" in docker and "COPY vendor/store" in docker
    assert "HEALTHCHECK" in docker and "scripts/healthcheck.sh" in docker

    compose = (root / "docker-compose.yml").read_text(encoding="utf-8")
    assert "env_file: .env" in compose and "fleet_data:/data" in compose and "healthcheck" in compose
    for rel in ("docker-entrypoint.sh", "scripts/deploy.sh", "scripts/healthcheck.sh"):
        path = root / rel
        assert path.is_file(), rel
        assert os.access(path, os.X_OK), rel
    entry = (root / "docker-entrypoint.sh").read_text(encoding="utf-8")
    assert "DATA_DIR" in entry and "AUTH_SECRET" in entry and "FLEET101_FIRST_ADMIN_EMAIL" in entry
    deploy = (root / "scripts" / "deploy.sh").read_text(encoding="utf-8")
    assert "docker compose build" in deploy and "docker compose up -d" in deploy and "healthcheck.sh" in deploy

    env = (root / ".env.example").read_text(encoding="utf-8")
    for setting in ("DATA_DIR", "DATABASE_URL", "AUTH_SECRET", "FLEET101_FIRST_ADMIN_EMAIL", "FLEET101_TIMEZONE",
                    "FLEET101_OVERDUE_GRACE_HOURS", "PLATFORM_COUNTRY", "PLATFORM_CURRENCY", "PLATFORM_TAX_RATE",
                    "EMAIL_PROVIDER", "SENDGRID_API_KEY", "SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASS",
                    "AWS_REGION", "DEFAULT_FROM_EMAIL", "KIMI_API_KEY"):
        assert setting in env, setting

    readme = (root / "README.md").read_text(encoding="utf-8")
    assert "12 to 128" in readme  # stated password limits
    assert "Australia/Sydney" in readme and "FLEET101_TIMEZONE" in readme  # stated default time zone
    assert "24" in readme and "FLEET101_OVERDUE_GRACE_HOURS" in readme  # stated default grace
    assert "FLEET101_FIRST_ADMIN_EMAIL" in readme and "no owner" in readme.lower()
    assert "PLATFORM_TAX_RATE" in readme and "PLATFORM_CURRENCY" in readme and "PLATFORM_COUNTRY" in readme
    assert "KIMI_API_KEY" in readme and "I do not know" in readme
    assert "recorded" in readme.lower() and "no money is moved" in readme.lower()


def test_page_carries_role_controls_assets_and_clears_session(app_client):
    page = app_client.get("/")
    assert page.status_code == 200 and "text/html" in page.headers.get("content-type", "")
    html = page.text
    for needle in ("Sign in", "First administrator", "Forgot password", "Create the first owner",
                   "Record payment", "Add a machine", "Raise dispute", "Verify audit chain",
                   "Ask Fleet101", "Download PDF", "Correct booking", "Create renter account"):
        assert needle in html, needle
    # phone and desktop layout, session storage of the token, bearer header and sign-out clearing
    assert 'name="viewport"' in html and "overflow-x:hidden" in html and "min-height:44px" in html
    assert "sessionStorage" in html and "Authorization" in html and "Bearer " in html
    assert "signout-btn" in html and "doSignOutLocal" in html
    assert "PAY_NOTE" in html and "no money is moved by this product" in html.lower()
    assert "overdue" in html.lower() and "FLEET101_FIRST_ADMIN_EMAIL" in html
    # no record is embedded in the served page: no customer id or record data is present
    assert not re.search(r"fleet_[0-9a-f]{16}", html)


def test_user_auth_block_backs_registration_sign_in_password_reset_and_closure(app_client, monkeypatch):
    """B2: sign-in, password change, reset link and account closure are done by the user_auth block."""
    from factory_stamped import store_blocks

    ua = store_blocks.load("user_auth")
    calls: dict[str, int] = {}
    for name in ("register", "sign_in", "who", "change_password", "start_reset", "finish_reset", "block"):
        original = getattr(ua.Accounts, name)

        def wrapped(self, *args, _name=name, _original=original, **kwargs):
            calls[_name] = calls.get(_name, 0) + 1
            return _original(self, *args, **kwargs)

        monkeypatch.setattr(ua.Accounts, name, wrapped)

    registered = app_client.post("/auth/register", body={
        "email": OWNER_EMAIL, "password": OWNER_PASSWORD, "name": "Owner One"})
    assert registered.status_code == 200, registered.text
    login = app_client.post("/auth/login", body={"email": OWNER_EMAIL, "password": OWNER_PASSWORD})
    assert login.status_code == 200, login.text
    token = login.json()["access_token"]
    assert app_client.get("/auth/me", token).status_code == 200

    changed = app_client.post("/auth/change-password", token, body={
        "old_password": OWNER_PASSWORD, "new_password": "NewStr0ngPass!24"})
    assert changed.status_code == 200, changed.text

    created = app_client.post("/renters", token, body={
        "email": "closed@example.com", "password": "RenterPass!23", "name": "To Close",
        "company_name": "Close Co", "phone": "+61290000000", "address": "1 George St"})
    assert created.status_code == 200, created.text
    closed = app_client.post("/auth/close-account", token, body={"user_id": created.json()["id"]})
    assert closed.status_code == 200 and closed.json()["blocked"] is True

    SINK.mailbox.clear()
    started = app_client.post("/auth/start-reset", body={"email": OWNER_EMAIL})
    assert started.status_code == 200 and started.json()["sent"] is True
    message = wait_for_mail(lambda m: "Reset your Fleet101 password" in m["raw"] and OWNER_EMAIL in ",".join(m["to"]))
    assert message is not None
    match = re.search(r"token=([A-Za-z0-9_\-]+)", mail_text(message))
    assert match
    finished = app_client.post("/auth/finish-reset", body={
        "token": match.group(1), "new_password": "ResetStr0ng!23"})
    assert finished.status_code == 200 and finished.json()["changed"] is True

    for needed in ("register", "sign_in", "who", "change_password", "start_reset", "finish_reset", "block"):
        assert calls.get(needed, 0) >= 1, f"the user_auth block {needed} was not called"


def test_multi_tenant_rbac_block_owns_tenant_members_and_permission_checks(app_client, monkeypatch):
    """B3: first owner tenant, renter members and every permission check come from multi_tenant_rbac."""
    from factory_stamped import store_blocks

    mod = store_blocks.load("multi_tenant_rbac")
    calls: dict[str, int] = {}
    for name in ("create_customer", "add_member", "check"):
        original = getattr(mod.Access, name)

        def wrapped(self, *args, _name=name, _original=original, **kwargs):
            calls[_name] = calls.get(_name, 0) + 1
            return _original(self, *args, **kwargs)

        monkeypatch.setattr(mod.Access, name, wrapped)

    registered = app_client.post("/auth/register", body={
        "email": OWNER_EMAIL, "password": OWNER_PASSWORD, "name": "Owner One"})
    assert registered.status_code == 200, registered.text
    login = app_client.post("/auth/login", body={"email": OWNER_EMAIL, "password": OWNER_PASSWORD})
    token = login.json()["access_token"]
    created = app_client.post("/renters", token, body={
        "email": "member@example.com", "password": "RenterPass!23", "name": "Member One",
        "company_name": "Member Co", "phone": "+61290000000", "address": "2 George St"})
    assert created.status_code == 200, created.text
    machine = app_client.post("/machines", token, body={
        "fleet_ref": "EX-RBAC-001", "machine_class": "excavator", "size_tonnes": 5,
        "hour_meter": 100, "home_yard": "Sydney Yard"})
    assert machine.status_code == 200, machine.text
    renter_login = app_client.post("/auth/login", body={"email": "member@example.com", "password": "RenterPass!23"})
    assert renter_login.status_code == 200, renter_login.text
    assert app_client.get("/machines", renter_login.json()["access_token"]).status_code == 200

    for needed in ("create_customer", "add_member", "check"):
        assert calls.get(needed, 0) >= 1, f"the multi_tenant_rbac block {needed} was not called"
