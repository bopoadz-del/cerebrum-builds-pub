"""Application entry point: app.main:app."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from . import dispatcher, documents
from .config import get_settings
from .errors import AppError, error_response
from .metrics import MetricsMiddleware
from .routes import (admin, assistant, auth, cylinders, diaries, documents as documents_routes, evidence, exports,
                     inspections, nonconformances, notifications, pours, projects, reports, system, temperatures)
from .store import store

log = logging.getLogger("pour_platform")

STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Missing or too-short required secrets raise here and stop startup; they are never replaced
    # by random process-local values.
    settings = get_settings()
    try:
        settings.ensure_dirs()
    except Exception:
        log.warning("DATA_DIR could not be created")
    try:
        store()
    except Exception as exc:
        log.warning("database store unavailable at startup: %s", type(exc).__name__)
    try:
        documents.ensure_authority_seeds_for_existing()
    except Exception as exc:
        log.warning("authority document seeding skipped: %s", type(exc).__name__)
    try:
        dispatcher.start()
    except Exception:
        pass
    yield
    try:
        await dispatcher.stop()
    except Exception:
        pass


app = FastAPI(title="Concrete Pour Management Platform", version="1.0.0", lifespan=lifespan)
app.add_middleware(MetricsMiddleware)

# The routes declared open without a sign-in: the page, health and metrics, and the sign-in/account
# entry points. Every other route refuses a request with no bearer token at once, before any body,
# query or form validation runs, so an unauthenticated caller always meets HTTP 401.
_OPEN_EXACT = {
    ("GET", "/"), ("GET", "/health"), ("GET", "/metrics"),
    ("POST", "/api/auth/register"), ("POST", "/api/auth/login"), ("POST", "/api/auth/refresh"),
    ("POST", "/api/auth/forgot-password"), ("POST", "/api/auth/reset-password"),
    ("POST", "/api/auth/confirm-email/start"), ("POST", "/api/auth/confirm-email/confirm"),
}


@app.middleware("http")
async def require_sign_in(request: Request, call_next):
    path = request.url.path
    method = request.method.upper()
    if method == "OPTIONS" or path.startswith("/static/") or (method, path) in _OPEN_EXACT:
        return await call_next(request)
    header = request.headers.get("Authorization") or ""
    parts = header.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        return JSONResponse(status_code=401, content={"detail": "sign-in is required"})
    return await call_next(request)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    response.headers.setdefault("Content-Security-Policy",
                                "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'")
    return response


@app.exception_handler(AppError)
async def app_error_handler(request: Request, exc: AppError):
    return error_response(exc)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    errors = exc.errors()
    first = errors[0] if errors else {}
    loc = [str(x) for x in first.get("loc", []) if x not in ("body", "query", "path")]
    field = loc[-1] if loc else None
    msg = first.get("msg") or "validation error"
    detail = f"{field}: {msg}" if field else msg
    body = {"detail": detail, "errors": errors}
    if field:
        body["field"] = field
    return JSONResponse(status_code=422, content=body)


@app.exception_handler(Exception)
async def unhandled_error_handler(request: Request, exc: Exception):
    log.exception("unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "the request could not be completed"})


for r in (system.router, auth.router, admin.router, projects.router, pours.router, inspections.router,
          temperatures.router, cylinders.router, nonconformances.router, diaries.router, evidence.router,
          documents_routes.router, assistant.router, notifications.router, reports.router, exports.router):
    app.include_router(r)

if STATIC_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
