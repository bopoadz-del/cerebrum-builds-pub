"""Shared fixtures and helpers for the whole suite.

Boots the product in-process against a fresh temporary DATA_DIR with test secrets set through
the environment (never written in the product), creates one first administrator through the
public routes, and offers an ApiWorld helper that drives only public routes.
"""
from __future__ import annotations

import atexit
import base64
import os
import re
import secrets
import shutil
import tempfile
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

TEST_PASSWORD = "Correct-Horse-42"
ADMIN_EMAIL = "site.admin@example.com"
SECOND_ADMIN_EMAIL = "other.admin@example.com"

_DATA_ROOT = tempfile.mkdtemp(prefix="pour-platform-suite-")
os.environ["DATA_DIR"] = _DATA_ROOT
os.environ["AUTH_SECRET"] = secrets.token_urlsafe(48)
os.environ["DATA_ENCRYPTION_KEY"] = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii")
os.environ["FIRST_ADMIN_EMAIL"] = ADMIN_EMAIL.lower()
os.environ["TIME_ZONE"] = "UTC"
for _name in ("DATABASE_URL", "SMTP_URL", "NOTIFY_WEBHOOK_URL", "NOTIFY_WEBHOOK_SECRET", "EMAIL_PROVIDER",
              "SMTP_HOST", "SMTP_USER", "SMTP_PASS", "SENDGRID_API_KEY", "DEFAULT_FROM_EMAIL",
              "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "DEEPSEEK_API_KEY",
              "OPENAI_BASE_URL", "AI_MODEL", "MAX_UPLOAD_MB"):
    os.environ.pop(_name, None)


def _cleanup() -> None:
    shutil.rmtree(_DATA_ROOT, ignore_errors=True)


atexit.register(_cleanup)


def pytest_sessionfinish(session, exitstatus):  # noqa: ANN001
    _cleanup()


class ApiWorld:
    """Drives the product through its public HTTP routes only."""

    def __init__(self, client) -> None:
        self.client = client
        self.users: dict[str, dict[str, Any]] = {}
        self.customer_id: str = ""
        self.project_id: str = ""            # Riverside Tower (onboarded project, admin is sole role holder)
        self.project2_id: str = ""           # Harbour Annex (role workflow project)
        self.second_customer_id: str = ""
        self.second_project_id: str = ""     # another customer's project
        self.contractor_id: str = ""
        self.engineer_id: str = ""
        self.quality_id: str = ""
        self.client_rep_id: str = ""
        self.admin_id: str = ""

    # ---------- base HTTP ----------
    def request(self, method: str, path: str, who: str | None = None, **kwargs: Any):
        headers = kwargs.pop("headers", None)
        if who is not None:
            headers = {**(headers or {}), **self.auth(who)}
        return self.client.request(method, path, headers=headers, **kwargs)

    def get(self, path: str, who: str | None = None, **kwargs: Any):
        return self.request("GET", path, who=who, **kwargs)

    def post(self, path: str, who: str | None = None, **kwargs: Any):
        return self.request("POST", path, who=who, **kwargs)

    def put(self, path: str, who: str | None = None, **kwargs: Any):
        return self.request("PUT", path, who=who, **kwargs)

    def ok(self, response, expected: int = 200) -> Any:
        assert response.status_code == expected, (
            f"expected HTTP {expected}, got {response.status_code}: {response.text[:500]}")
        return response.json()

    # ---------- auth helpers ----------
    def login(self, email: str, password: str = TEST_PASSWORD, mfa_code: str | None = None) -> dict[str, Any]:
        body: dict[str, Any] = {"email": email, "password": password}
        if mfa_code is not None:
            body["mfa_code"] = mfa_code
        response = self.client.post("/api/auth/login", json=body)
        data = self.ok(response)
        data["issued_at"] = time.time()
        return data

    def auth(self, who: str) -> dict[str, str]:
        cred = self.users[who]
        if time.time() - float(cred.get("issued_at") or 0) > 600:
            rotated = self.client.post("/api/auth/refresh", json={"refresh_token": cred["refresh_token"]})
            if rotated.status_code == 200:
                data = rotated.json()
                cred.update({"access_token": data["access_token"], "refresh_token": data["refresh_token"],
                             "issued_at": time.time()})
            else:
                fresh = self.login(cred["email"], cred["password"])
                cred.update({"access_token": fresh["access_token"], "refresh_token": fresh["refresh_token"],
                             "issued_at": time.time()})
        return {"Authorization": "Bearer " + cred["access_token"]}

    def find_token(self, headers: dict[str, str], subject_word: str = "confirm") -> str:
        notices = self.ok(self.client.get("/api/notifications", headers=headers))["notices"]
        for notice in notices:
            if subject_word.lower() in (notice.get("subject") or "").lower():
                match = re.search(r"token: (\S+)", notice.get("message") or "")
                if match:
                    return match.group(1)
        raise AssertionError(f"no notice with a token and subject containing {subject_word!r}: {notices!r}")

    def register_user(self, email: str, name: str, password: str = TEST_PASSWORD,
                      confirm: bool = True, store_as: str | None = None) -> dict[str, Any]:
        response = self.client.post("/api/auth/register",
                                    json={"email": email, "password": password, "name": name})
        registered = self.ok(response)
        signed_in = self.login(email, password)
        headers = {"Authorization": "Bearer " + signed_in["access_token"]}
        if confirm:
            info = self.ok(self.client.get("/api/auth/session", headers=headers))
            if not info.get("email_confirmed"):
                token = self.find_token(headers, "confirm")
                self.ok(self.client.post("/api/auth/confirm-email/confirm", json={"token": token}))
        record = {
            "email": email, "password": password, "name": name, "user_id": registered["user_id"],
            "access_token": signed_in["access_token"], "refresh_token": signed_in["refresh_token"],
            "issued_at": time.time(),
        }
        if store_as:
            self.users[store_as] = record
        return record

    def onboard(self, who_or_headers: Any, email: str, org_name: str, project_name: str,
                timezone_name: str = "Europe/London", confirm_email: str | None = None) -> dict[str, Any]:
        headers = self.auth(who_or_headers) if isinstance(who_or_headers, str) else who_or_headers
        body = {
            "organization_name": org_name, "project_name": project_name, "timezone": timezone_name,
            "confirm_email": confirm_email or email,
        }
        return self.ok(self.client.post("/api/onboarding/organization", headers=headers, json=body))

    def grant(self, user_id: str, project_id: str, role: str, admin: str = "admin") -> dict[str, Any]:
        response = self.client.post("/api/admin/members/role", headers=self.auth(admin),
                                    json={"user_id": user_id, "project_id": project_id, "project_role": role})
        return self.ok(response)

    # ---------- domain helpers ----------
    def pour_payload(self, project_id: str, **overrides: Any) -> dict[str, Any]:
        tag = uuid.uuid4().hex[:8]
        payload: dict[str, Any] = {
            "project_id": project_id, "element_name": f"Wall {tag}", "location": "Level 1 grid A",
            "drawing_ref": "S-101", "spec_ref": "Project Specification Rev 4", "concrete_grade": "C30/37",
            "shape": "rectangular", "length_m": 12, "width_m": 0.4, "thickness_m": 3.5,
            "element_count": 1, "waste_percent": 5,
        }
        payload.update(overrides)
        return payload

    def plan_pour(self, project_id: str | None = None, who: str = "admin", **overrides: Any) -> dict[str, Any]:
        payload = self.pour_payload(project_id or self.project2_id, **overrides)
        return self.ok(self.post("/api/pours", who=who, json=payload))

    def future_iso(self, hours: float = 72.0) -> str:
        return (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat()

    def now_iso(self) -> str:
        return datetime.now(timezone.utc).isoformat()

    def create_ir(self, pour_id: str, who: str = "contractor", *, requested_at: str | None = None,
                  points: list[dict[str, Any]] | None = None, structural: bool = False,
                  **overrides: Any) -> dict[str, Any]:
        body: dict[str, Any] = {
            "activity": "Concrete pour", "location": "Level 1 grid A", "drawing_ref": "S-101",
            "spec_ref": "Project Specification Rev 4",
            "requested_at": requested_at or self.future_iso(72),
            "checks": ["reinforcement cover", "formwork alignment"],
            "signatory": "Site Engineer",
            "structural_hold_point": structural,
            "points": points or [{"description": "Reinforcement cover and spacing",
                                   "point_type": "hold", "criterion": "Cover 40 mm as drawing S-101"}],
        }
        body.update(overrides)
        return self.ok(self.post(f"/api/pours/{pour_id}/inspection-requests", who=who, json=body))

    def record_result(self, ir_id: str, result: str = "ACCEPTED", who: str = "engineer",
                      **overrides: Any) -> dict[str, Any]:
        body: dict[str, Any] = {"result": result}
        body.update(overrides)
        return self.ok(self.post(f"/api/inspection-requests/{ir_id}/result", who=who, json=body))

    def started_pour(self, project_id: str | None = None, *, who: str = "admin",
                     contractor: str | None = None, engineer: str | None = None,
                     grade: str = "C30/37", mass_concrete: bool = False, **pour_overrides: Any) -> dict[str, Any]:
        contractor_who = contractor or who
        engineer_who = engineer or who
        planned = self.plan_pour(project_id or self.project2_id, who=contractor_who, concrete_grade=grade,
                                 mass_concrete=mass_concrete, **pour_overrides)
        ir = self.create_ir(planned["pour_id"], who=contractor_who)
        self.record_result(ir["ir_id"], "ACCEPTED", who=engineer_who)
        started = self.ok(self.post(f"/api/pours/{planned['pour_id']}/start", who=contractor_who,
                                    json={"started_at": self.now_iso()}))
        return {"pour": planned, "ir": ir, "started": started, "pour_id": planned["pour_id"], "ir_id": ir["ir_id"]}

    def add_readings(self, pour_id: str, temps: list[Any], durations: list[Any], who: str = "admin",
                     core: list[Any] | None = None, surface: list[Any] | None = None) -> dict[str, Any]:
        body: dict[str, Any] = {"temperatures_c": temps, "duration_hours": durations,
                                "recorded_at": self.now_iso()}
        if core is not None:
            body["core_temperatures_c"] = core
        if surface is not None:
            body["surface_temperatures_c"] = surface
        return self.ok(self.post(f"/api/pours/{pour_id}/temperature-readings", who=who, json=body))

    def upload_evidence(self, record_path: str, who: str, content: bytes = b"evidence bytes",
                        filename: str = "photo.jpg", description: str = "site photograph",
                        expires_on: str | None = None, media_type: str = "image/jpeg") -> dict[str, Any]:
        data: dict[str, Any] = {"description": description}
        if expires_on:
            data["expires_on"] = expires_on
        files = {"file": (filename, content, media_type)}
        return self.ok(self.post(f"{record_path}/evidence", who=who, files=files, data=data))


def _register_and_confirm(world: ApiWorld, email: str, name: str, store_as: str) -> dict[str, Any]:
    return world.register_user(email, name, store_as=store_as)


@pytest.fixture(scope="session")
def client():
    """The product's ASGI app served in-process with a fresh temporary DATA_DIR."""
    from fastapi.testclient import TestClient
    from app import config

    config.reset_settings()
    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(scope="session")
def world(client) -> ApiWorld:
    w = ApiWorld(client)

    # First administrator: only the e-mail named by FIRST_ADMIN_EMAIL becomes administrator.
    admin = w.register_user(ADMIN_EMAIL, "Site Admin", store_as="admin")
    w.admin_id = admin["user_id"]
    org = w.onboard("admin", ADMIN_EMAIL, "BuildCo Concrete", "Riverside Tower", "Europe/London")
    assert org["first_admin"] is True
    w.customer_id = org["customer_id"]
    w.project_id = org["project_id"]

    # Second project in the same customer, used for the role-based workflow.
    p2 = w.ok(w.post("/api/projects", who="admin",
                     json={"name": "Harbour Annex", "site_name": "Harbour Site", "timezone": "Europe/London",
                           "spec_reference": "Project Specification Rev 4"}))
    w.project2_id = p2["project_id"]

    # Dedicated role holders on project 2.
    for key, email, name, role in (
        ("contractor", "contractor@example.com", "Cora Contractor", "contractor"),
        ("engineer", "engineer@example.com", "Eli Engineer", "supervising_engineer"),
        ("quality", "quality@example.com", "Quinn Quality", "quality_manager"),
        ("client", "client@example.com", "Cara Client", "client_representative"),
    ):
        user = w.register_user(email, name, store_as=key)
        w.grant(user["user_id"], w.project2_id, role)
        setattr(w, f"{'client_rep' if key == 'client' else key}_id", user["user_id"])
    # The administrator also holds supervising_engineer on project 2, so no holder decides their own record.
    w.grant(w.admin_id, w.project2_id, "supervising_engineer")

    # A second customer with its own first administrator (created while FIRST_ADMIN_EMAIL named them).
    from app import config
    original_first_admin = os.environ.get("FIRST_ADMIN_EMAIL", "")
    os.environ["FIRST_ADMIN_EMAIL"] = SECOND_ADMIN_EMAIL.lower()
    config.reset_settings()
    try:
        second = w.register_user(SECOND_ADMIN_EMAIL, "Other Admin", store_as="second")
        org2 = w.onboard("second", SECOND_ADMIN_EMAIL, "OtherBuild Ltd", "Other Yard", "UTC")
        assert org2["first_admin"] is True
        w.second_customer_id = org2["customer_id"]
        w.second_project_id = org2["project_id"]
    finally:
        os.environ["FIRST_ADMIN_EMAIL"] = original_first_admin
        config.reset_settings()

    return w
