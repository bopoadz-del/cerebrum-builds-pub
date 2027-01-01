"""The product boots: health, the page, opening the installation and signing in, and 401 without a sign-in.

Its own settings are set here, before app.main is imported, so the suite passes with no secrets in the environment.
"""

from __future__ import annotations

import os
import tempfile

os.environ.setdefault("DATA_DIR", os.path.join(tempfile.gettempdir(), "hiredesk-smoke-data"))
os.environ.setdefault("AUTH_SECRET", "test-only-secret-that-is-long-enough-0123456789")
os.environ.setdefault("INSTALL_ADMIN_EMAIL", "owner@example.com")
os.environ.setdefault("INSTALL_ADMIN_SETUP_CODE", "SETUP-CODE-FOR-TESTS-9Q4W")
os.environ.setdefault("PLATFORM_TIMEZONE", "Australia/Sydney")


def test_health_answers_when_the_store_answers(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "store": True}


def test_page_is_html_with_a_body(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]
    assert "<html" in r.text.lower() and "HireDesk" in r.text


def test_bootstrap_then_sign_in(client):
    from conftest import OWNER, bootstrap, login
    boot = bootstrap(client)
    assert boot["role"] == "manager" and boot["is_installation_admin"] is True
    pair = login(client, OWNER["email"], OWNER["password"])
    assert pair["access_token"] and pair["refresh_token"]
    assert pair["role"] == "manager" and pair["shop_id"] == boot["shop_id"]
    me = client.get("/api/me", headers={"Authorization": f"Bearer {pair['access_token']}"})
    assert me.status_code == 200
    assert me.json()["shop_name"] == "Harbour Hire"


def test_routes_refuse_without_sign_in(client):
    for method, path in [("get", "/api/me"), ("get", "/api/customers"), ("get", "/api/tools"),
                         ("get", "/api/bookings"), ("get", "/api/operations/today"),
                         ("post", "/api/bookings"), ("get", "/api/audit"), ("post", "/api/chat"),
                         ("get", "/api/reports/monthly"), ("get", "/api/notifications")]:
        r = getattr(client, method)(path)
        assert r.status_code == 401, (method, path, r.status_code)


def test_bootstrap_refuses_wrong_code_and_second_use(client):
    from conftest import OWNER, bootstrap
    wrong = dict(OWNER, setup_code="NOT-THE-CODE")
    r = client.post("/api/install/bootstrap", json=wrong)
    assert r.status_code == 403
    bootstrap(client)
    again = client.post("/api/install/bootstrap", json=OWNER)
    assert again.status_code == 409


def test_bootstrap_refused_when_no_install_admin_is_named(client, monkeypatch):
    from conftest import OWNER
    import os
    monkeypatch.delenv("INSTALL_ADMIN_EMAIL", raising=False)
    r = client.post("/api/install/bootstrap", json=OWNER)
    assert r.status_code == 403
    assert "INSTALL_ADMIN_EMAIL" in r.json()["detail"]


def test_sign_in_says_the_same_for_unknown_email_and_wrong_password(client):
    from conftest import OWNER, bootstrap
    bootstrap(client)
    unknown = client.post("/api/auth/login", json={"email": "nobody@example.com", "password": "whatever-123"})
    wrong = client.post("/api/auth/login", json={"email": OWNER["email"], "password": "wrong-password-123"})
    assert unknown.status_code == 401 and wrong.status_code == 401
    assert unknown.json()["detail"] == wrong.json()["detail"]


def test_change_password_refuses_short_and_ends_other_sessions(client):
    from conftest import OWNER, bootstrap, login
    bootstrap(client)
    first = login(client, OWNER["email"], OWNER["password"])
    second = login(client, OWNER["email"], OWNER["password"])
    short = client.post("/api/auth/change-password", json={"old_password": OWNER["password"], "new_password": "short"},
                        headers={"Authorization": f"Bearer {first['access_token']}"})
    assert short.status_code == 422 and short.json().get("field") == "new_password"
    changed = client.post("/api/auth/change-password",
                          json={"old_password": OWNER["password"], "new_password": "HireDesk-Owner-2027-New!"},
                          headers={"Authorization": f"Bearer {first['access_token']}"})
    assert changed.status_code == 200
    other = client.get("/api/me", headers={"Authorization": f"Bearer {second['access_token']}"})
    assert other.status_code == 401
    mine = client.get("/api/me", headers={"Authorization": f"Bearer {first['access_token']}"})
    assert mine.status_code == 200


def test_ci_runs_the_whole_suite_and_the_smoke_settings_stand_before_the_app_is_imported():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    ci = (root / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    runs = [line.strip() for line in ci.splitlines() if line.strip().startswith("run:")]
    assert any(line == "run: python -m pytest -q" for line in runs), runs
    for selection in ["-k", "--ignore", "--deselect", "-x", "--lf", "--ff"]:
        assert selection not in ci, selection
    assert "pip install -c factory_stamped/constraints.txt -r requirements.txt" in ci
    smoke = (root / "tests" / "test_smoke.py").read_text(encoding="utf-8")
    head = smoke.split("def test_", 1)[0]
    for name in ["DATA_DIR", "AUTH_SECRET", "INSTALL_ADMIN_EMAIL", "INSTALL_ADMIN_SETUP_CODE"]:
        assert name in head, name
    code = "\n".join(line for line in head.splitlines() if not line.lstrip().startswith("#"))
    assert "import app.main" not in code and "from app" not in code
