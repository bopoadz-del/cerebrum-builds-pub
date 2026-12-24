"""Health route, page route and sign-in gate tests."""

from __future__ import annotations

from tests.conftest import auth_headers, setup_actors, signup


def test_health_healthy_when_store_answers(client):
    response = client.get("/health")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "healthy"
    assert body["store"]
    assert body["detail"]


def test_health_unhealthy_when_store_cannot_be_reached(client, env, monkeypatch):
    bad_path = env / "not-a-directory"
    bad_path.write_text("file, not a store directory", encoding="utf-8")
    monkeypatch.setenv("HANDY_DATA_DIR", str(bad_path))
    response = client.get("/health")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "unhealthy"
    assert body["detail"]


def test_page_served_as_html_with_body(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers.get("content-type", "")
    assert "Handy" in response.text
    # The page carries its controls and behaviour, not an empty shell.
    assert "signin-form" in response.text
    assert "job-form" in response.text
    assert "ask-btn" in response.text or "question-input" in response.text


def test_protected_routes_refuse_without_sign_in(client):
    protected = [
        ("GET", "/v1/auth/me", None),
        ("GET", "/v1/jobs", None),
        ("POST", "/v1/jobs", {"trade_category": "plumbing"}),
        ("GET", "/v1/bids", None),
        ("GET", "/v1/certificates", None),
        ("GET", "/v1/invoices", None),
        ("GET", "/v1/ledger", None),
        ("GET", "/v1/payouts", None),
        ("GET", "/v1/audit", None),
        ("GET", "/v1/audit/verify", None),
        ("GET", "/v1/exports?kind=jobs&format=csv", None),
        ("GET", "/v1/admin/users", None),
        ("POST", "/v1/answers", {"question": "what is my job status"}),
    ]
    for method, path, body in protected:
        response = client.request(method, path, json=body) if body is not None else client.request(method, path)
        assert response.status_code == 401, (method, path, response.status_code, response.text)
    # An invalid token is refused too.
    response = client.get("/v1/auth/me", headers={"Authorization": "Bearer not-a-real-token"})
    assert response.status_code == 401


def test_password_minimum_and_admin_bootstrap(client):
    first = signup(client, "first@handy.ae", ["customer", "contractor", "admin"], "First User")
    assert first.status_code == 200, first.text
    first_profiles = first.json()["profiles"]
    assert isinstance(first_profiles, dict)
    assert set(first_profiles.keys()) == {"customer", "contractor", "admin"}
    assert all(isinstance(v, str) and v for v in first_profiles.values())

    short = signup(client, "short@handy.ae", ["customer"], "Short Pass", password="short")
    assert short.status_code == 422
    assert "password" in short.text

    later_admin = signup(client, "sneaky@handy.ae", ["admin"], "Sneaky Admin")
    assert later_admin.status_code in (403, 422)
    assert "admin" in later_admin.text

    headers = auth_headers(client, "first@handy.ae")
    me = client.get("/v1/auth/me", headers=headers)
    assert me.status_code == 200
    assert set(me.json()["roles"]) == {"customer", "contractor", "admin"}
    # Sign-in with a fixed hardwired password/token is not accepted.
    bad = client.post("/v1/auth/signin", json={"email": "first@handy.ae", "password": "password"})
    assert bad.status_code == 401


def test_signin_refused_when_secret_key_missing(client, monkeypatch):
    signup(client, "customer@handy.ae", ["customer"], "Customer One")
    monkeypatch.delenv("HANDY_SECRET_KEY")
    response = client.post("/v1/auth/signin",
                           json={"email": "customer@handy.ae", "password": "T3stOnly-Passw0rd!"})
    assert response.status_code == 503
    assert "HANDY_SECRET_KEY" in response.text
