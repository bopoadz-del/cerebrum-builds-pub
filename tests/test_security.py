"""Security, identity, tenancy, session, page, CI and deployment checks."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import struct
import subprocess
import sys
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PASSWORD = "Correct-Horse-42"


def _totp(secret_b32: str, when: float) -> str:
    """RFC 6238 six-digit code (SHA-1, 30 second step) as an authenticator app shows it."""
    mac = hmac.new(base64.b32decode(secret_b32, casefold=True), struct.pack(">Q", int(when // 30)), hashlib.sha1).digest()
    offset = mac[-1] & 0x0F
    return str((struct.unpack(">I", mac[offset:offset + 4])[0] & 0x7FFFFFFF) % 1_000_000).zfill(6)


# ---------------------------------------------------------------------------
# Open and protected routes
# ---------------------------------------------------------------------------

OPEN_PATHS = {
    ("GET", "/"), ("GET", "/health"), ("GET", "/metrics"),
    ("POST", "/api/auth/register"), ("POST", "/api/auth/login"), ("POST", "/api/auth/refresh"),
    ("POST", "/api/auth/forgot-password"), ("POST", "/api/auth/reset-password"),
    ("POST", "/api/auth/confirm-email/start"), ("POST", "/api/auth/confirm-email/confirm"),
}


def test_every_route_not_declared_open_refuses_without_sign_in_401(client, world):
    schema = client.get("/openapi.json", headers=world.auth("admin")).json()
    checked = 0
    for path, methods in schema["paths"].items():
        for method in methods:
            method_upper = method.upper()
            if method_upper not in ("GET", "POST", "PUT", "DELETE", "PATCH"):
                continue
            if (method_upper, path) in OPEN_PATHS:
                continue
            concrete = re.sub(r"\{[^}]+\}", "missing-id", path)
            response = client.request(method_upper, concrete, json={})
            assert response.status_code == 401, (
                f"{method_upper} {path} without sign-in answered {response.status_code}: {response.text[:200]}")
            checked += 1
    assert checked >= 90  # every planned route beyond the open ones

    # Open routes do answer without sign-in.
    assert client.get("/").status_code == 200
    assert client.get("/health").status_code == 200
    assert client.get("/metrics").status_code == 200
    assert client.post("/api/auth/refresh", json={}).status_code == 422
    assert client.post("/api/auth/login", json={"email": "nobody@example.com", "password": "x"}).status_code == 401
    # A made-up bearer token is refused like no sign-in at all.
    assert client.get("/api/auth/session", headers={"Authorization": "Bearer made-up-token"}).status_code == 401
    # A token with a tampered payload keeps nobody signed in.
    login = client.post("/api/auth/login", json={"email": "site.admin@example.com", "password": PASSWORD}).json()
    parts = login["access_token"].split(".")
    claims = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
    claims["sub"] = "someone-else"
    forged = parts[0] + "." + base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=") + "." + parts[2]
    assert client.get("/api/auth/session", headers={"Authorization": "Bearer " + forged}).status_code == 401


def test_page_route_html_controls_accessibility_and_client_refresh_resend(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers.get("content-type", "")
    html = response.text
    assert "<html" in html.lower() and "<body" in html.lower()
    assert len(html) > 5000

    # Every action has a control on the page, role-aware containers, refusals beside buttons,
    # named pick-lists (not internal ids), and the client refresh-and-resend rule.
    actions = set(re.findall(r'data-action="([^"]+)"', html))
    for required in ("plan-pour", "start-pour", "finish-pour", "close-pour", "reopen-pour",
                     "create-ir", "ir-result", "correct-ir-result", "correct-ir", "create-ncr",
                     "ncr-transition", "correct-ncr", "temperature-readings", "correct-reading",
                     "early-strength", "curing-time", "formwork-striking", "approval-request",
                     "approval-decide", "approval-withdraw", "temperature-exceedance",
                     "exceedance-decision", "cylinder-tests", "correct-test", "strength-acceptance",
                     "create-diary", "diary-confirm", "diary-close", "diary-correct",
                     "upload-evidence", "evidence-get", "evidence-replace", "upload-document",
                     "search-documents", "assistant-ask", "notify", "register", "audit",
                     "dashboard-layout", "admin-limits", "defect-table", "grant-role",
                     "close-member", "clear-totp", "change-password", "onboarding", "create-project",
                     "project-settings", "exceedance-authority", "export-pour", "export-striking",
                     "export-ir", "export-ncr", "export-diary", "export-cylinder-tests"):
        assert required in actions, f"missing page control data-action {required}"
    assert 'id="btn-logout"' in html and 'id="btn-totp-setup"' in html
    assert 'id="btn-send-open"' in html and 'id="btn-run-escalations"' in html
    assert 'data-roles=' in html  # role-aware controls
    assert 'role="alert"' in html and 'data-error' in html  # refusals beside the button pressed
    selector_sources = set(re.findall(r'data-source="([^"]+)"', html))
    assert {"projects", "pours", "members", "grades", "setting-keys"} <= selector_sources
    assert 'name="user_id" data-source="members"' in html or "data-source=\"members\"" in html
    assert 'name="pour_id" data-source="pours"' in html
    # No control asks a user to type an internal numeric id for a known list.
    assert 'placeholder="user id"' not in html.lower()
    # Readings, approval requests, approvals, exceedances and evidence are picked by name, not typed.
    for source in ("readings", "approval_requests", "approvals", "exceedances", "evidence"):
        assert source in selector_sources
    for old_typed in ('<input name="reading_id"', '<input name="approval_request_id"',
                      '<input name="approval_id"', '<input name="exceedance_id"', '<input name="evidence_id"'):
        assert old_typed not in html
    # Records are rendered as structured tables/fields, not raw JSON in <pre> blocks.
    assert "<pre" not in html.lower()
    assert 'class="output"' in html

    script = (ROOT / "app" / "static" / "app.js").read_text(encoding="utf-8")
    # 401 triggers refresh then re-sends the same request with the same idempotency key and values.
    assert "res.resp.status === 401" in script and "refreshTokens()" in script
    assert "same idempotency key" in script or "SAME idempotency key" in script
    assert "clearState" in script or "localStorage.removeItem" in script or "tokens = null" in script
    # Sign-out clears what the last person saw.
    assert "async function logout" in script
    # New control for the cylinder test register export exists and calls the route.
    assert "form-export-cylinder-tests" in script and "/exports/cylinder-tests" in script
    # TOTP setup/confirm/stop controls and fresh idempotency key per press
    assert "newKey()" in script and "/api/auth/totp/setup" in script and "/api/auth/totp/confirm" in script
    assert "/api/auth/totp/stop" in script
    # Records render structurally and controls are gated by the record's state, not only by role.
    assert "function buildTableView" in script and "function showOutput" in script
    assert "applyStateRules" in script and "state-note" in script
    assert "Open at cited place" in script and "openCitationUrl" in script and "URL.createObjectURL(blob)" in script

    styles = (ROOT / "app" / "static" / "styles.css").read_text(encoding="utf-8")
    assert "viewport" in html
    assert "@media (max-width: 600px)" in styles and "grid-template-columns: 1fr" in styles
    assert ":focus-visible" in styles and "min-height: 2.5rem" in styles


# ---------------------------------------------------------------------------
# Health, CI, Dockerfile and settings
# ---------------------------------------------------------------------------

def test_health_route_healthy_only_when_store_answers(client):
    healthy = client.get("/health")
    assert healthy.status_code == 200
    body = healthy.json()
    assert body["status"] == "healthy" and body["store"] == "ok" and body["data_dir"] == "writable"

    # Started with the store setting pointing at an unreachable store, it answers unhealthy.
    import tempfile
    temp_data = tempfile.mkdtemp(prefix="pour-unhealthy-")
    env = os.environ.copy()
    env.update({
        "DATA_DIR": temp_data,
        "AUTH_SECRET": "health-check-secret-" + uuid.uuid4().hex + uuid.uuid4().hex,
        "DATA_ENCRYPTION_KEY": base64.urlsafe_b64encode(os.urandom(32)).decode("ascii"),
        "DATABASE_URL": "sqlite:////proc/no-such-directory-xyz/app.db",
        "FIRST_ADMIN_EMAIL": "",
    })
    for name in ("SMTP_URL", "NOTIFY_WEBHOOK_URL", "EMAIL_PROVIDER", "SMTP_HOST"):
        env.pop(name, None)
    code = (
        "import json\n"
        "from fastapi.testclient import TestClient\n"
        "from app.main import app\n"
        "with TestClient(app) as c:\n"
        "    r = c.get('/health')\n"
        "    print('RESULT ' + json.dumps({'status': r.status_code, 'body': r.json()}))\n"
    )
    try:
        proc = subprocess.run([sys.executable, "-c", code], env=env, cwd=str(ROOT),
                              capture_output=True, text=True, timeout=120)
    finally:
        import shutil
        shutil.rmtree(temp_data, ignore_errors=True)
    assert proc.returncode == 0, proc.stderr[-1000:]
    result_line = [line for line in proc.stdout.splitlines() if line.startswith("RESULT ")][-1]
    payload = json.loads(result_line[len("RESULT "):])
    assert payload["status"] == 503
    assert payload["body"]["status"] == "unhealthy" and payload["body"]["store"] == "unreachable"


def test_ci_file_runs_the_declared_whole_suite_as_one_plain_pytest_step():
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    run_lines = [line.strip() for line in ci.splitlines() if line.strip().startswith(("run:", "run :"))]
    # yaml may put the command on the next line; collect the raw text for assertions too
    assert "python -m pytest" in ci
    pytest_lines = [line.strip() for line in ci.splitlines()
                    if "pytest" in line.lower() and not line.strip().startswith("#")]
    run_commands = [line.split("run:", 1)[1].strip() for line in ci.splitlines() if "run:" in line]
    pytest_commands = [command for command in run_commands if "pytest" in command.lower()]
    assert len(pytest_commands) == 1, f"exactly one test step expected: {pytest_commands}"
    command = pytest_commands[0]
    assert command == "python -m pytest", f"the declared test command must be plain: {command!r}"
    assert command.split("pytest", 1)[1].strip() == "", "no pytest option may select or narrow tests"
    for forbidden in (" -k", "--ignore", "tests/test_", "::", " -x", "--maxfail", " -q"):
        assert forbidden not in command
    # installs constrained requirements and dev requirements
    assert "factory_stamped/constraints.txt" in ci
    assert "requirements.txt" in ci and "requirements-dev.txt" in ci
    # dependency audit and static security scan are their own steps
    assert "pip-audit -r requirements.txt" in ci
    assert "bandit -r app -q" in ci
    # README declares the same command
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "python -m pytest" in readme


def test_dockerfile_builds_boots_and_answers_health():
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "factory_stamped/constraints.txt" in dockerfile
    assert "requirements.txt" in dockerfile
    assert "factory_stamped/" in dockerfile
    assert "vendor/store" in dockerfile or "COPY vendor/" in dockerfile
    assert "vendor/blocks" in dockerfile or "COPY vendor/" in dockerfile
    assert "EXPOSE 8000" in dockerfile
    assert "HEALTHCHECK" in dockerfile and "/health" in dockerfile
    entry = re.search(r"^ENTRYPOINT\s+(\[.*\])\s*$", dockerfile, re.M)
    cmd = re.search(r"^CMD\s+(\[.*\])\s*$", dockerfile, re.M)
    assert entry and cmd, "ENTRYPOINT and CMD must be JSON lists"
    argv = json.loads(entry.group(1)) + json.loads(cmd.group(1))
    assert argv == ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
    assert "COPY README.md" in dockerfile and (ROOT / "README.md").is_file()
    # The Dockerfile must not leave out vendor/store with a dockerignore.
    for ignore in (".dockerignore", ".gitignore"):
        path = ROOT / ignore
        if path.is_file():
            text = path.read_text(encoding="utf-8")
            assert "vendor/store" not in text or "!" in text


def test_env_example_names_deploy_settings_with_no_secret_and_readme_states_defaults():
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    names = set(re.findall(r"^([A-Z][A-Z0-9_]*)=(.*)$", example, re.M))
    mapping = {name: value.strip() for name, value in names}
    for required in ("DATA_DIR", "DATABASE_URL", "AUTH_SECRET", "DATA_ENCRYPTION_KEY", "TIME_ZONE",
                     "FIRST_ADMIN_EMAIL", "MAX_UPLOAD_MB", "EMAIL_PROVIDER", "SMTP_HOST", "SMTP_PORT",
                     "SMTP_USER", "SMTP_PASS", "SENDGRID_API_KEY", "AWS_REGION", "DEFAULT_FROM_EMAIL",
                     "SMTP_URL", "NOTIFY_WEBHOOK_URL", "NOTIFY_WEBHOOK_SECRET",
                     "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "DEEPSEEK_API_KEY",
                     "OPENAI_BASE_URL", "AI_MODEL"):
        assert required in mapping, f"{required} missing from .env.example"
        assert mapping[required] == "", f"{required} must be empty in .env.example (no usable secret)"
    # No non-empty value anywhere in .env.example
    for line in example.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        assert stripped.endswith("="), f"value present in .env.example: {stripped}"

    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for phrase in ("TIME_ZONE", "UTC", "FIRST_ADMIN_EMAIL", "DATA_ENCRYPTION_KEY", "AES-256-GCM",
                   "12 to 128", "TOTP", "50 concurrent users", "20,000 stored records",
                   "100 simultaneous writes", "1.0 s", "same_person", "withdraw",
                   "backup.sh", "restore.sh", "rollback.sh", "ANTHROPIC_API_KEY", "SMTP_URL",
                   "NOTIFY_WEBHOOK_URL", "no AI model is connected"):
        assert phrase.lower() in readme.lower(), f"README does not state {phrase!r}"


def test_declared_settings_are_actually_read_and_used(world, client):
    from app import clock
    from app.config import get_settings

    settings = get_settings()
    assert settings.auth_secret == os.environ["AUTH_SECRET"] and len(settings.auth_secret) >= 32
    assert settings.data_encryption_key == os.environ["DATA_ENCRYPTION_KEY"]
    assert settings.time_zone == "UTC"
    assert settings.first_admin_email == "site.admin@example.com"
    assert settings.max_upload_mb == 25
    # DATA_DIR is used: the store database and product folders live under it.
    data_dir = Path(os.environ["DATA_DIR"])
    assert settings.data_dir == data_dir.resolve()
    assert (data_dir / "app.db").is_file()
    session = world.ok(world.get("/api/auth/session", who="admin"))
    assert session["email_confirmed"] is True and session["ai_connected"] is False
    assert session["user_id"] == world.admin_id
    assert world.project_id in session["project_ids"]
    assert "admin" in session["roles"] and "admin.manage" in session["permissions"]
    # TIME_ZONE is read through one clock source for today/now.
    assert clock.today().isoformat() == datetime.now(timezone.utc).date().isoformat()
    assert clock.today("Pacific/Midway").isoformat() == datetime.now(timezone(timedelta(hours=-11))).date().isoformat()
    # FIRST_ADMIN_EMAIL made the admin; a different sign-up was not made administrator.
    assert world.ok(world.get(f"/api/projects/{world.second_project_id}", who="second"))["project_id"] == world.second_project_id
    # MAX_UPLOAD_MB and other deploy settings are named in README/.env.example (tested) and the AI keys were
    # read to report no model connected; DATA_ENCRYPTION_KEY encrypted originals (tested in workflows).
    assert client.get("/metrics").status_code == 200


# ---------------------------------------------------------------------------
# Identity: registration, sessions, refresh rotation, passwords, reset, email, TOTP
# ---------------------------------------------------------------------------

def test_registration_password_policy_and_duplicate_email(world, client):
    email = f"policy-{uuid.uuid4().hex[:6]}@example.com"
    short = client.post("/api/auth/register", json={"email": email, "password": "too-short", "name": "Short"})
    assert short.status_code == 422 and short.json()["field"] == "password"
    assert "12" in short.json()["detail"]
    too_long = client.post("/api/auth/register", json={"email": email, "password": "A" * 129, "name": "Long"})
    assert too_long.status_code == 422 and too_long.json()["field"] == "password"
    assert "too long" in too_long.json()["detail"].lower()
    same_as_email = client.post("/api/auth/register", json={"email": email, "password": email, "name": "X"})
    assert same_as_email.status_code == 422 and same_as_email.json()["field"] == "password"
    bad_email = client.post("/api/auth/register", json={"email": "not-an-email", "password": PASSWORD, "name": "X"})
    assert bad_email.status_code == 422 and bad_email.json()["field"] == "email"
    missing = client.post("/api/auth/register", json={"email": email, "password": PASSWORD})
    assert missing.status_code == 422 and missing.json()["field"] == "name"

    # Registration itself raises the one-time confirmation notice through notification only; no token in the reply.
    key = f"reg-{uuid.uuid4().hex}"
    created = client.post("/api/auth/register", json={"email": email, "password": PASSWORD, "name": "Policy User",
                                                      "idempotency_key": key})
    assert created.status_code == 200
    body = created.json()
    assert set(body) == {"user_id", "email", "name", "password_policy"}
    assert "token" not in json.dumps(body).lower()
    assert isinstance(body["password_policy"], str)
    assert "12" in body["password_policy"] and "128" in body["password_policy"]
    duplicate = client.post("/api/auth/register", json={"email": email, "password": PASSWORD, "name": "Again"})
    assert duplicate.status_code == 409
    repeat = client.post("/api/auth/register", json={"email": email, "password": PASSWORD, "name": "Policy User",
                                                     "idempotency_key": key})
    assert repeat.status_code == 200 and repeat.json()["user_id"] == body["user_id"]

    # A password of 128 characters is accepted (only too short / too long are refused).
    long_ok = client.post("/api/auth/register", json={"email": f"long-{uuid.uuid4().hex[:5]}@example.com",
                                                       "password": "B" * 128, "name": "Long OK"})
    assert long_ok.status_code == 200


def test_refresh_rotation_single_use_logout_and_sessions(world, client):
    email = f"rotate-{uuid.uuid4().hex[:6]}@example.com"
    registered = world.register_user(email, "Rotate User", confirm=True)
    first_login = world.login(email, PASSWORD)
    access1, refresh1 = first_login["access_token"], first_login["refresh_token"]
    headers1 = {"Authorization": "Bearer " + access1}

    session = client.get("/api/auth/session", headers=headers1)
    assert session.status_code == 200
    info = session.json()
    assert info["email"] == email and info["user_id"] == registered["user_id"]
    assert info["email_confirmed"] is True and info["ai_connected"] is False
    assert "project_ids" in info and "roles" in info and "permissions" in info

    sessions = client.get("/api/auth/sessions", headers=headers1)
    assert sessions.status_code == 200
    assert sessions.json()["count"] == len(sessions.json()["sessions"]) >= 1
    assert any(s.get("this") for s in sessions.json()["sessions"])

    rotated = client.post("/api/auth/refresh", json={"refresh_token": refresh1})
    assert rotated.status_code == 200
    pair2 = rotated.json()
    assert pair2["refresh_token"] != refresh1 and pair2["access_token"]
    assert client.get("/api/auth/session", headers={"Authorization": "Bearer " + pair2["access_token"]}).status_code == 200

    # A made-up refresh token is refused.
    made_up = client.post("/api/auth/refresh", json={"refresh_token": "made-up-refresh-token"})
    assert made_up.status_code == 401
    # A spent refresh token is refused AND that session ends.
    reused = client.post("/api/auth/refresh", json={"refresh_token": refresh1})
    assert reused.status_code == 401
    assert client.get("/api/auth/session", headers={"Authorization": "Bearer " + pair2["access_token"]}).status_code == 401
    assert client.post("/api/auth/refresh", json={"refresh_token": pair2["refresh_token"]}).status_code == 401
    assert client.post("/api/auth/refresh", json={}).status_code == 422

    # Signing out ends the current session; the token stops working.
    fresh = world.login(email, PASSWORD)
    fresh_headers = {"Authorization": "Bearer " + fresh["access_token"]}
    assert client.get("/api/auth/session", headers=fresh_headers).status_code == 200
    out = client.post("/api/auth/logout", headers=fresh_headers)
    assert out.status_code == 200 and out.json()["signed_out"] is True
    assert client.get("/api/auth/session", headers=fresh_headers).status_code == 401


def test_metrics_field_is_text_and_new_account_and_password_fields_have_planned_types(world, client):
    metrics_body = world.ok(client.get("/metrics"))
    assert isinstance(metrics_body["metrics"], str) and "pour_requests_total" in metrics_body["metrics"]
    email = f"types-{uuid.uuid4().hex[:6]}@example.com"
    registered = world.ok(client.post("/api/auth/register", json={
        "email": email, "password": PASSWORD, "name": "Types User"}))
    assert isinstance(registered["password_policy"], str)
    signed_in = world.login(email, PASSWORD)
    headers = {"Authorization": "Bearer " + signed_in["access_token"]}
    changed = world.ok(client.post("/api/auth/change-password", headers=headers,
                                   json={"old_password": PASSWORD, "new_password": "Another-Horse-77"}))
    assert isinstance(changed["other_sessions_ended"], bool)
    # The plan's totp/stop sample gives only the password; when codes are not on it answers idempotently.
    stopped = world.ok(client.post("/api/auth/totp/stop", headers=headers,
                                   json={"password": "Another-Horse-77"}))
    assert stopped["totp_enabled"] is False


def test_required_secrets_stop_startup_when_missing(tmp_path):
    code = (
        "import json\n"
        "try:\n"
        "    from fastapi.testclient import TestClient\n"
        "    from app.main import app\n"
        "    with TestClient(app):\n"
        "        pass\n"
        "    print('RESULT ' + json.dumps({'started': True}))\n"
        "except Exception as exc:\n"
        "    print('RESULT ' + json.dumps({'started': False, 'error': str(exc)}))\n"
    )
    env = os.environ.copy()
    env["DATA_DIR"] = str(tmp_path)
    env.pop("AUTH_SECRET", None)
    env.pop("DATA_ENCRYPTION_KEY", None)
    proc = subprocess.run([sys.executable, "-c", code], env=env, cwd=str(ROOT),
                          capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr[-500:]
    payload = json.loads([l for l in proc.stdout.splitlines() if l.startswith("RESULT ")][-1][len("RESULT "):])
    assert payload["started"] is False and "AUTH_SECRET" in payload["error"]
    env["AUTH_SECRET"] = "s" * 40
    proc2 = subprocess.run([sys.executable, "-c", code], env=env, cwd=str(ROOT),
                           capture_output=True, text=True, timeout=60)
    payload2 = json.loads([l for l in proc2.stdout.splitlines() if l.startswith("RESULT ")][-1][len("RESULT "):])
    assert payload2["started"] is False and "DATA_ENCRYPTION_KEY" in payload2["error"]


def test_deploy_named_first_admin_registration_is_confirmed_and_onboards(world, client):
    from app import config
    email = f"deployadmin-{uuid.uuid4().hex[:6]}@example.com"
    original = os.environ.get("FIRST_ADMIN_EMAIL", "")
    os.environ["FIRST_ADMIN_EMAIL"] = email
    config.reset_settings()
    try:
        registered = world.ok(client.post("/api/auth/register", json={
            "email": email, "password": PASSWORD, "name": "Deploy Admin"}))
        signed_in = world.login(email, PASSWORD)
        headers = {"Authorization": "Bearer " + signed_in["access_token"]}
        session = world.ok(client.get("/api/auth/session", headers=headers))
        assert session["email_confirmed"] is True
        org = world.ok(client.post("/api/onboarding/organization", headers=headers, json={
            "organization_name": "Deploy Admin Co", "project_name": "Deploy Project",
            "timezone": "UTC", "confirm_email": email}))
        assert org["first_admin"] is True and "admin" in org["roles"]
        assert registered["user_id"] == signed_in["user_id"]
        # Admin routes now answer for the onboarded first administrator.
        assert world.ok(client.get("/api/admin/members", headers=headers))["count"] >= 1
        assert world.ok(client.get("/api/admin/settings/limits", headers=headers))["settings"]
        assert world.ok(client.get("/api/admin/ai/status", headers=headers))["ai_connected"] is False
        notice = world.ok(client.post("/api/notifications/notify", headers=headers, json={
            "recipient_user_id": registered["user_id"], "kind": "system",
            "subject": "Site notice", "message": "Please review the open inspection requests."}))
        assert notice["notice_id"]
        assert world.ok(client.post("/api/escalations/run", headers=headers, json={}))["checked_at"]
        assert "events" in world.ok(client.get("/api/audit", headers=headers, params={"limit": 10, "verify": "true"}))
    finally:
        os.environ["FIRST_ADMIN_EMAIL"] = original
        config.reset_settings()


def test_change_password_ends_other_sessions_and_requires_current_password(world, client):
    email = f"change-{uuid.uuid4().hex[:6]}@example.com"
    world.register_user(email, "Change User", confirm=True)
    session_a = world.login(email, PASSWORD)
    session_b = world.login(email, PASSWORD)
    headers_a = {"Authorization": "Bearer " + session_a["access_token"]}
    headers_b = {"Authorization": "Bearer " + session_b["access_token"]}

    wrong = client.post("/api/auth/change-password", headers=headers_a,
                        json={"old_password": "Wrong-Password-99", "new_password": "New-Horse-42-Now"})
    assert wrong.status_code == 401
    short = client.post("/api/auth/change-password", headers=headers_a,
                        json={"old_password": PASSWORD, "new_password": "short"})
    assert short.status_code == 422 and short.json()["field"] == "new_password"
    missing = client.post("/api/auth/change-password", headers=headers_a, json={"old_password": PASSWORD})
    assert missing.status_code == 422 and missing.json()["field"] == "new_password"
    new_password = "Changed-Horse-88"
    changed = client.post("/api/auth/change-password", headers=headers_a,
                          json={"old_password": PASSWORD, "new_password": new_password})
    assert changed.status_code == 200
    result = changed.json()
    assert result["changed"] is True
    assert isinstance(result["other_sessions_ended"], bool) and result["other_sessions_ended"] is True
    assert isinstance(result["sessions_ended"], int) and result["sessions_ended"] >= 1
    # The current session remains; the other session is over and its refresh token is ended.
    assert client.get("/api/auth/session", headers=headers_a).status_code == 200
    assert client.get("/api/auth/session", headers=headers_b).status_code == 401
    assert client.post("/api/auth/refresh", json={"refresh_token": session_b["refresh_token"]}).status_code == 401
    # Old password no longer signs in; new one does.
    assert client.post("/api/auth/login", json={"email": email, "password": PASSWORD}).status_code == 401
    assert client.post("/api/auth/login", json={"email": email, "password": new_password}).status_code == 200


def test_forgot_and_reset_password_one_time_token_only_through_notification(world, client):
    email = f"reset-{uuid.uuid4().hex[:6]}@example.com"
    registered = world.register_user(email, "Reset User", confirm=True)
    login_before = world.login(email, PASSWORD)
    old_headers = {"Authorization": "Bearer " + login_before["access_token"]}

    unknown = client.post("/api/auth/forgot-password", json={"email": f"nobody-{uuid.uuid4().hex[:5]}@example.com"})
    assert unknown.status_code == 404
    missing = client.post("/api/auth/forgot-password", json={})
    assert missing.status_code == 422 and missing.json()["field"] == "email"
    requested = client.post("/api/auth/forgot-password", json={"email": email})
    assert requested.status_code == 200
    reply = requested.json()
    assert set(reply) == {"message"} and "token" not in json.dumps(reply).lower()

    # The one-time link arrives in the person's notifications only.
    inbox = client.get("/api/notifications", headers=old_headers).json()["notices"]
    reset_notice = [n for n in inbox if "reset" in (n.get("subject") or "").lower()][0]
    token = re.search(r"token: (\S+)", reset_notice["message"]).group(1)
    assert token not in json.dumps(reply)

    made_up = client.post("/api/auth/reset-password", json={"token": "made-up-reset-token", "new_password": "Another-Horse-77"})
    assert made_up.status_code == 422
    short = client.post("/api/auth/reset-password", json={"token": token, "new_password": "short"})
    assert short.status_code == 422 and short.json()["field"] == "new_password"
    missing = client.post("/api/auth/reset-password", json={"token": token})
    assert missing.status_code == 422 and missing.json()["field"] == "new_password"
    new_password = "Reset-Horse-77"
    done = client.post("/api/auth/reset-password", json={"token": token, "new_password": new_password})
    assert done.status_code == 200 and done.json()["changed"] is True
    # Every session ended by the reset; old password fails; new password works; token works once.
    assert client.get("/api/auth/session", headers=old_headers).status_code == 401
    assert client.post("/api/auth/login", json={"email": email, "password": PASSWORD}).status_code == 401
    assert client.post("/api/auth/login", json={"email": email, "password": new_password}).status_code == 200
    second_use = client.post("/api/auth/reset-password", json={"token": token, "new_password": "Yet-Another-88"})
    assert second_use.status_code == 422
    assert registered["email"] == email


def test_email_confirmation_routes_and_unconfirmed_onboarding_blocked(world, client):
    email = f"confirm-{uuid.uuid4().hex[:6]}@example.com"
    user = world.register_user(email, "Confirm User", confirm=False)
    headers = {"Authorization": "Bearer " + user["access_token"]}
    session = client.get("/api/auth/session", headers=headers).json()
    assert session["email_confirmed"] is False

    # Onboarding before confirming the e-mail is refused.
    onboarding = client.post("/api/onboarding/organization", headers=headers, json={
        "organization_name": "Unconfirmed Co", "project_name": "P", "timezone": "UTC", "confirm_email": email})
    assert onboarding.status_code == 403

    unknown = client.post("/api/auth/confirm-email/start", json={"email": f"nobody-{uuid.uuid4().hex[:5]}@example.com"})
    assert unknown.status_code == 404
    resent = client.post("/api/auth/confirm-email/start", json={"email": email})
    assert resent.status_code == 200 and "token" not in json.dumps(resent.json()).lower()
    notices = client.get("/api/notifications", headers=headers).json()["notices"]
    confirm_notice = [n for n in notices if "confirm" in (n.get("subject") or "").lower()][0]
    token = re.search(r"token: (\S+)", confirm_notice["message"]).group(1)

    made_up = client.post("/api/auth/confirm-email/confirm", json={"token": "made-up-confirm-token"})
    assert made_up.status_code == 422
    missing = client.post("/api/auth/confirm-email/confirm", json={})
    assert missing.status_code == 422 and missing.json()["field"] == "token"
    confirmed = client.post("/api/auth/confirm-email/confirm", json={"token": token})
    assert confirmed.status_code == 200
    assert confirmed.json()["confirmed"] is True and confirmed.json()["email"] == email
    assert client.get("/api/auth/session", headers=headers).json()["email_confirmed"] is True
    # The token works once.
    assert client.post("/api/auth/confirm-email/confirm", json={"token": token}).status_code == 422
    assert client.post("/api/auth/confirm-email/start", json={"email": email}).status_code == 409

    # confirm_email in onboarding must equal the signed-in account's own email.
    org_name = f"Confirm Org {uuid.uuid4().hex[:5]}"
    wrong_email = client.post("/api/onboarding/organization", headers=headers, json={
        "organization_name": org_name, "project_name": "P", "timezone": "UTC",
        "confirm_email": "someone-else@example.com"})
    assert wrong_email.status_code == 422 and wrong_email.json()["field"] == "confirm_email"


def test_totp_setup_confirm_login_stop_and_administrator_clear(world, client):
    email = f"totp-{uuid.uuid4().hex[:6]}@example.com"
    user = world.register_user(email, "Totp User", confirm=True)
    # Give the person a role on project 2 so they are a held member of the customer.
    world.grant(user["user_id"], world.project2_id, "contractor")
    headers = world.auth("totp") if "totp" in world.users else {"Authorization": "Bearer " + user["access_token"]}

    confirm_before_setup = client.post("/api/auth/totp/confirm", headers=headers, json={"code": "123456"})
    assert confirm_before_setup.status_code == 422  # nothing is being set up yet
    setup = client.post("/api/auth/totp/setup", headers=headers)
    assert setup.status_code == 200
    setup_body = setup.json()
    assert setup_body["secret"] and setup_body["uri"].startswith("otpauth://totp/")
    assert setup_body["totp_enabled"] is False
    secret = setup_body["secret"]
    # The setup secret is shown only on this screen, never in a notice.
    assert secret not in json.dumps(client.get("/api/notifications", headers=headers).json())

    bad_confirm = client.post("/api/auth/totp/confirm", headers=headers, json={"code": "000000"})
    assert bad_confirm.status_code == 422 and bad_confirm.json()["field"] == "code"
    # Confirm with the code from the previous half minute so the next (current) code can sign in.
    now = time.time()
    previous_code = _totp(secret, now - 30)
    confirmed = client.post("/api/auth/totp/confirm", headers=headers, json={"code": previous_code})
    assert confirmed.status_code == 200 and confirmed.json()["totp_enabled"] is True
    missing_code = client.post("/api/auth/totp/confirm", headers=headers, json={})
    assert missing_code.status_code == 422 and missing_code.json()["field"] == "code"

    # Without a code sign-in is refused; with a current code it succeeds; a used code cannot be reused.
    no_code = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert no_code.status_code == 401
    current_code = _totp(secret, time.time())
    with_code = client.post("/api/auth/login", json={"email": email, "password": PASSWORD, "mfa_code": current_code})
    assert with_code.status_code == 200
    reused_code = client.post("/api/auth/login", json={"email": email, "password": PASSWORD, "mfa_code": current_code})
    assert reused_code.status_code == 401
    # A wrong code is refused.
    assert client.post("/api/auth/login", json={"email": email, "password": PASSWORD, "mfa_code": "111111"}).status_code == 401

    signin_headers = {"Authorization": "Bearer " + with_code.json()["access_token"]}
    # Turning codes off needs the password and, while codes are on, a valid current code.
    no_password = client.post("/api/auth/totp/stop", headers=signin_headers, json={})
    assert no_password.status_code == 422 and no_password.json()["field"] == "password"
    wrong_code = client.post("/api/auth/totp/stop", headers=signin_headers,
                             json={"password": PASSWORD, "mfa_code": "222222"})
    assert wrong_code.status_code == 401
    next_code = _totp(secret, time.time() + 30)
    stopped = client.post("/api/auth/totp/stop", headers=signin_headers,
                          json={"password": PASSWORD, "mfa_code": next_code})
    assert stopped.status_code == 200 and stopped.json()["totp_enabled"] is False
    assert client.post("/api/auth/login", json={"email": email, "password": PASSWORD}).status_code == 200

    # A second person loses their authenticator: an administrator clears it; they enrol again and keep their records.
    email2 = f"lost-{uuid.uuid4().hex[:6]}@example.com"
    lost = world.register_user(email2, "Lost Phone", confirm=True)
    world.grant(lost["user_id"], world.project2_id, "contractor")
    lost_login = world.login(email2, PASSWORD)
    lost_headers = {"Authorization": "Bearer " + lost_login["access_token"]}
    # Keep a record this person entered before losing the phone.
    pour = world.ok(client.post("/api/pours", headers=lost_headers,
                                json=world.pour_payload(world.project2_id)))
    setup2 = client.post("/api/auth/totp/setup", headers=lost_headers).json()
    secret2 = setup2["secret"]
    assert client.post("/api/auth/totp/confirm", headers=lost_headers,
                       json={"code": _totp(secret2, time.time() - 30)}).status_code == 200
    assert client.post("/api/auth/login", json={"email": email2, "password": PASSWORD}).status_code == 401
    # Only an administrator may clear it.
    assert client.post(f"/api/admin/members/{lost['user_id']}/clear-totp", headers=lost_headers).status_code == 403
    cleared = client.post(f"/api/admin/members/{lost['user_id']}/clear-totp", headers=world.auth("admin"))
    assert cleared.status_code == 200
    assert cleared.json()["totp_enabled"] is False and cleared.json()["user_id"] == lost["user_id"]
    after_clear = client.post("/api/auth/login", json={"email": email2, "password": PASSWORD})
    assert after_clear.status_code == 200
    new_headers = {"Authorization": "Bearer " + after_clear.json()["access_token"]}
    assert client.get(f"/api/pours/{pour['pour_id']}", headers=new_headers).status_code == 200
    # They can set up again with a fresh secret.
    setup3 = client.post("/api/auth/totp/setup", headers=new_headers)
    assert setup3.status_code == 200 and setup3.json()["secret"] != secret2
    unknown_member = client.post(f"/api/admin/members/{uuid.uuid4().hex}/clear-totp", headers=world.auth("admin"))
    assert unknown_member.status_code == 404


def test_administrator_closes_account_preserving_records(world, client):
    email = f"leaver-{uuid.uuid4().hex[:6]}@example.com"
    leaver = world.register_user(email, "Leaving Person", confirm=True)
    world.grant(leaver["user_id"], world.project2_id, "contractor")
    login = world.login(email, PASSWORD)
    headers = {"Authorization": "Bearer " + login["access_token"]}
    pour = world.ok(client.post("/api/pours", headers=headers, json=world.pour_payload(world.project2_id)))
    diary = world.ok(client.post("/api/diaries", headers=headers, json={
        "project_id": world.project2_id, "site_name": f"Leaver Site {uuid.uuid4().hex[:5]}",
        "diary_date": datetime.now(timezone.utc).date().isoformat(), "weather": "fine",
        "labour_and_plant": "2", "activities": "inspection"}))

    # Members can see the active member before closure; non-admins cannot close anyone.
    members = world.ok(client.get("/api/admin/members", headers=world.auth("admin")))
    assert any(m["user_id"] == leaver["user_id"] and not m["blocked"] for m in members["members"])
    assert client.post(f"/api/admin/members/{leaver['user_id']}/close", headers=headers).status_code == 403

    self_close = client.post(f"/api/admin/members/{world.admin_id}/close", headers=world.auth("admin"))
    assert self_close.status_code == 422 and self_close.json()["field"] == "user_id"
    closed = client.post(f"/api/admin/members/{leaver['user_id']}/close", headers=world.auth("admin"))
    assert closed.status_code == 200
    body = closed.json()
    assert body["user_id"] == leaver["user_id"] and body["blocked"] is True
    assert body["records_preserved"] >= 2

    # No sign-in or old token works for the closed account.
    assert client.get("/api/auth/session", headers=headers).status_code == 401
    assert client.post("/api/auth/login", json={"email": email, "password": PASSWORD}).status_code == 403
    # The records entered before closure are still there for the customer.
    assert client.get(f"/api/pours/{pour['pour_id']}", headers=world.auth("admin")).status_code == 200
    assert client.get(f"/api/diaries/{diary['diary_id']}", headers=world.auth("admin")).status_code == 200
    # A blocked member is no longer a held recipient for notices.
    notify_blocked = client.post("/api/notifications/notify", headers=world.auth("admin"), json={
        "recipient_user_id": leaver["user_id"], "kind": "system", "subject": "Hello", "message": "Hello"})
    assert notify_blocked.status_code == 404
    unknown = client.post(f"/api/admin/members/{uuid.uuid4().hex}/close", headers=world.auth("admin"))
    assert unknown.status_code == 404


# ---------------------------------------------------------------------------
# Tenancy and record visibility
# ---------------------------------------------------------------------------

def test_another_customers_records_are_invisible_404_and_customer_comes_from_token(world, client):
    second = world.auth("second")
    # Create records in the first customer.
    p2 = world.project2_id
    pour = world.plan_pour(p2, who="contractor")
    ir = world.create_ir(pour["pour_id"], who="contractor")
    ncr = world.ok(client.post("/api/nonconformances", headers=world.auth("engineer"), json={
        "pour_id": pour["pour_id"], "location": "L1", "requirement_quoted": "r",
        "observation_date": datetime.now(timezone.utc).date().isoformat(), "observation_text": "o",
        "defect_type": "Void", "work_type": "Wall", "supplier_name": "S"}))
    diary = world.ok(client.post("/api/diaries", headers=world.auth("contractor"), json={
        "project_id": p2, "site_name": f"Tenant Site {uuid.uuid4().hex[:5]}",
        "diary_date": datetime.now(timezone.utc).date().isoformat(), "weather": "fine",
        "labour_and_plant": "1", "activities": "pour"}))
    evidence = world.upload_evidence(f"/api/pours/{pour['pour_id']}", "contractor",
                                     content=b"tenant secret photo", filename="secret.jpg", description="photo")
    docs = world.ok(client.get(f"/api/projects/{p2}/documents", headers=world.auth("admin")))["documents"]
    doc_id = docs[0]["document_id"]

    # Reading any of another customer's records answers 404, never 403 and never the record.
    for path in (f"/api/pours/{pour['pour_id']}", f"/api/inspection-requests/{ir['ir_id']}",
                 f"/api/nonconformances/{ncr['ncr_id']}", f"/api/diaries/{diary['diary_id']}",
                 f"/api/documents/{doc_id}", f"/api/evidence/{evidence['evidence_id']}",
                 f"/api/cylinder-tests/{uuid.uuid4().hex}"):
        response = client.get(path, headers=second)
        assert response.status_code == 404, f"{path} answered {response.status_code}"
        assert "secret" not in response.text.lower()
    assert client.get(f"/api/evidence/{evidence['evidence_id']}/file", headers=second).status_code == 404
    assert client.get(f"/api/documents/{doc_id}/file", headers=second).status_code == 404
    assert client.get(f"/api/projects/{p2}", headers=second).status_code == 404
    assert client.get(f"/api/projects/{p2}/documents", headers=second).status_code == 404
    assert client.get(f"/api/projects/{p2}/settings", headers=second).status_code == 404
    assert client.post("/api/pours", headers=second, json=world.pour_payload(p2)).status_code == 404
    assert client.get("/api/pours", headers=second).json()["count"] >= 0
    listed_ids = {p["pour_id"] for p in client.get("/api/pours", headers=second).json()["pours"]}
    assert pour["pour_id"] not in listed_ids

    # The customer is the signed-in caller's, never a customer_id supplied in the body.
    spoofed = world.pour_payload(world.second_project_id, customer_id=world.customer_id)
    created = client.post("/api/pours", headers=second, json=spoofed)
    assert created.status_code == 200
    new_id = created.json()["pour_id"]
    assert client.get(f"/api/pours/{new_id}", headers=second).status_code == 200
    assert client.get(f"/api/pours/{new_id}", headers=world.auth("admin")).status_code == 404
    # The second customer's own list never contains the first customer's pour.
    assert new_id in {p["pour_id"] for p in client.get("/api/pours", headers=second).json()["pours"]}
    assert pour["pour_id"] not in {p["pour_id"] for p in client.get("/api/pours", headers=second).json()["pours"]}


def test_document_access_limited_to_people_holding_a_role_on_that_project(world, client):
    email = f"limited-{uuid.uuid4().hex[:6]}@example.com"
    world.register_user(email, "Limited Member", confirm=True)
    # No role yet: not even the organisation's project documents are visible.
    no_role = world.login(email, PASSWORD)
    no_role_headers = {"Authorization": "Bearer " + no_role["access_token"]}
    assert client.get(f"/api/projects/{world.project2_id}/documents", headers=no_role_headers).status_code in (403, 404)
    # Grant contractor on project 1 only.
    limited_login = world.login(email, PASSWORD)
    world.grant(limited_login["user_id"], world.project_id, "contractor")
    role_headers = {"Authorization": "Bearer " + world.login(email, PASSWORD)["access_token"]}
    p2_docs = world.ok(client.get(f"/api/projects/{world.project2_id}/documents", headers=world.auth("admin")))["documents"]
    p2_doc = p2_docs[0]["document_id"]
    p1_docs = world.ok(client.get(f"/api/projects/{world.project_id}/documents", headers=world.auth("admin")))["documents"]
    p1_doc = p1_docs[0]["document_id"]

    # Holder of a role on project 1 can read and download project 1 documents.
    assert client.get(f"/api/projects/{world.project_id}/documents", headers=role_headers).status_code == 200
    assert client.get(f"/api/documents/{p1_doc}", headers=role_headers).status_code == 200
    assert client.get(f"/api/documents/{p1_doc}/file", headers=role_headers).status_code == 200
    # Not a holder on project 2: listing, reading, downloading, searching and uploading are forbidden.
    assert client.get(f"/api/projects/{world.project2_id}/documents", headers=role_headers).status_code == 403
    assert client.get(f"/api/documents/{p2_doc}", headers=role_headers).status_code == 403
    assert client.get(f"/api/documents/{p2_doc}/file", headers=role_headers).status_code == 403
    assert client.get(f"/api/projects/{world.project2_id}/documents/search", headers=role_headers,
                      params={"q": "concrete"}).status_code == 403
    assert client.post(f"/api/projects/{world.project2_id}/documents", headers=role_headers,
                       files={"file": ("x.txt", b"secret doc", "text/plain")},
                       data={"title": "X", "document_type": "other"}).status_code == 403
    # Evidence also follows project access: project 2 evidence is hidden from a project 1-only member.
    pour2 = world.plan_pour(world.project2_id, who="contractor")
    ev = world.upload_evidence(f"/api/pours/{pour2['pour_id']}", "contractor",
                               content=b"project2 evidence", filename="e.txt", description="e", media_type="text/plain")
    assert client.get(f"/api/evidence/{ev['evidence_id']}", headers=role_headers).status_code == 403
    assert client.get(f"/api/evidence/{ev['evidence_id']}/file", headers=role_headers).status_code == 403


# ---------------------------------------------------------------------------
# First administrator, no hardcoded credentials, no secrets in logs, static scan
# ---------------------------------------------------------------------------

def test_first_administrator_is_named_by_deploy_setting_and_none_when_unset(world, client):
    from app import config
    # While FIRST_ADMIN_EMAIL names nobody, a fresh organisation gets no administrator.
    email = f"nobodyadmin-{uuid.uuid4().hex[:6]}@example.com"
    user = world.register_user(email, "No Admin", confirm=True)
    original = os.environ.get("FIRST_ADMIN_EMAIL", "")
    os.environ["FIRST_ADMIN_EMAIL"] = ""
    config.reset_settings()
    try:
        headers = {"Authorization": "Bearer " + world.login(email, PASSWORD)["access_token"]}
        org = client.post("/api/onboarding/organization", headers=headers, json={
            "organization_name": "NoAdmin Co", "project_name": "NoAdmin Project", "timezone": "UTC",
            "confirm_email": email})
        assert org.status_code == 200
        body = org.json()
        assert body["first_admin"] is False
        assert body["roles"] == ["member"]
        # They cannot administer the organisation.
        assert client.get("/api/admin/members", headers=headers).status_code == 403
        assert client.put("/api/admin/settings/limits", headers=headers,
                          json={"key": "striking_floor_hours", "value": 12, "source": "x"}).status_code == 403
        # The project has no project role holders for them.
        assert client.get(f"/api/projects/{body['project_id']}/settings", headers=headers).status_code == 403
    finally:
        os.environ["FIRST_ADMIN_EMAIL"] = original
        config.reset_settings()

    # The deploy-named person (our admin) was made first administrator; a role that decides over others
    # is granted only by somebody who has it (already covered by 403s for contractor/limited member).
    assert world.users["admin"]["email"] == "site.admin@example.com"


def test_no_fixed_token_or_password_in_product_files_is_accepted(world, client):
    # The sample password used by tests is nowhere in the product's code, env example or seed authority files.
    product_files = list((ROOT / "app").rglob("*"))
    for extra in (ROOT / ".env.example", ROOT / "README.md", ROOT / "Dockerfile"):
        product_files.append(extra)
    for path in product_files:
        if not path.is_file() or path.suffix in (".pyc", ".png", ".jpg", ".pdf"):
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        assert PASSWORD not in text, f"test password appears in {path}"
        assert "AUTH_SECRET=change" not in text and "AUTH_SECRET = \"" not in text
    # Wrong credentials and made-up/static tokens are refused.
    assert client.post("/api/auth/login", json={"email": "site.admin@example.com", "password": PASSWORD + "x"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": "site.admin@example.com", "password": "password"}).status_code == 401
    for token in ("static-token", "changeme", "test-token", ""):
        headers = {"Authorization": "Bearer " + token} if token else {}
        assert client.get("/api/auth/session", headers=headers).status_code == 401
    # Sign-in secrets come from the deploy environment only: .env.example has none (also checked separately).
    settings_text = (ROOT / "app" / "config.py").read_text(encoding="utf-8")
    assert "_env(\"AUTH_SECRET\")" in settings_text or "_env('AUTH_SECRET')" in settings_text
    assert "_env(\"DATA_ENCRYPTION_KEY\")" in settings_text or "_env('DATA_ENCRYPTION_KEY')" in settings_text


def test_no_secrets_or_passwords_are_logged(world, client, caplog):
    import logging
    caplog.set_level(logging.DEBUG)
    password = "Log-Secret-Horse-9"
    email = f"logs-{uuid.uuid4().hex[:6]}@example.com"
    client.post("/api/auth/register", json={"email": email, "password": password, "name": "Log Check"})
    login = client.post("/api/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200
    token = login.json()["access_token"]
    headers = {"Authorization": "Bearer " + token}
    client.get("/api/auth/session", headers=headers)
    client.post("/api/auth/logout", headers=headers)
    # Trigger an AI status/report path too.
    world.ok(world.get("/api/admin/ai/status", who="admin"))
    logged = caplog.text
    assert password not in logged
    assert os.environ["AUTH_SECRET"] not in logged
    assert os.environ["DATA_ENCRYPTION_KEY"] not in logged
    assert token not in logged
    assert "Authorization" not in logged or "Bearer " + token not in logged


def test_dependency_and_static_scan_steps_and_no_dangerous_patterns():
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "pip-audit -r requirements.txt" in ci
    assert "bandit -r app -q" in ci
    # Requirements include the pinned framework and all runtime/test packages the product imports.
    req = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    for package in ("fastapi", "uvicorn", "SQLAlchemy", "psycopg[binary]", "bcrypt", "cryptography",
                    "pydantic", "httpx", "aiofiles", "boto3", "python-docx", "PyMuPDF", "openpyxl",
                    "pypdf", "pypdfium2", "regex", "numpy", "scikit-learn", "python-multipart", "pytest"):
        assert re.search(rf"^{re.escape(package)}(\b|$)", req, re.M | re.I), f"{package} missing from requirements.txt"
    # No hard-coded credentials, shell=True, eval/exec or debug secrets in the product's code.
    for path in (ROOT / "app").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "shell=True" not in text, f"shell=True in {path}"
        assert not re.search(r"(?<![A-Za-z_])eval\s*\(", text), f"eval() in {path}"
        assert not re.search(r"(?<![A-Za-z_])exec\s*\(", text), f"exec() in {path}"
        assert "BEGIN PRIVATE KEY" not in text
    # Environment settings are validated by the product and deployment scripts are syntactically valid shell.
    for script in (ROOT / "scripts").glob("*.sh"):
        check = subprocess.run(["/bin/sh", "-n", str(script)], capture_output=True, text=True, timeout=30)
        assert check.returncode == 0, f"{script.name}: {check.stderr}"
    for script in ("deploy.sh", "backup.sh", "restore.sh", "rollback.sh", "healthcheck.sh"):
        assert (ROOT / "scripts" / script).is_file()
    assert (ROOT / "scripts" / "load_test.py").is_file()
    compile((ROOT / "scripts" / "load_test.py").read_text(encoding="utf-8"), "load_test.py", "exec")
