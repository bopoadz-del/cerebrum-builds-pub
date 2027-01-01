"""The FastAPI application of HireDesk: routers in order, errors mapped to 401/403/404/409/422/503, health and page."""

from __future__ import annotations

import logging
import sys

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import (api_auth, api_bookings, api_customers, api_damage, api_operations, api_tools, audit, booking_rules,
               chat, correction_service, documents, files, notifications, reports, settlement, store, web_ui)
from .errors import AppError, StoreUnavailable

log = logging.getLogger("hiredesk")

app = FastAPI(title="HireDesk", version="1.0.0", docs_url=None, redoc_url=None, openapi_url=None)


@app.exception_handler(AppError)
async def _app_error(request: Request, exc: AppError):
    body = exc.body()
    headers = {}
    wait = getattr(exc, "wait_s", None)
    if wait:
        headers["Retry-After"] = str(int(wait))
    return JSONResponse(status_code=exc.status, content=body, headers=headers)


@app.exception_handler(RequestValidationError)
async def _validation_error(request: Request, exc: RequestValidationError):
    first = (exc.errors() or [{}])[0]
    loc = [part for part in first.get("loc", []) if part not in ("body", "query", "path")]
    name = str(loc[-1]) if loc else "request"
    message = first.get("msg") or "the request is not right"
    return JSONResponse(status_code=422, content={"detail": f"{name}: {message}", "field": name})


@app.exception_handler(StarletteHTTPException)
async def _http_error(request: Request, exc: StarletteHTTPException):
    detail = exc.detail if isinstance(exc.detail, str) else "the request was refused"
    return JSONResponse(status_code=exc.status_code, content={"detail": detail})


@app.exception_handler(store.TryAgain)
async def _try_again(request: Request, exc: Exception):
    return JSONResponse(status_code=409, content={"detail": "another change was in the way: look at the record now and try again"})


@app.exception_handler(store.Refused)
async def _refused(request: Request, exc: Exception):
    return JSONResponse(status_code=422, content={"detail": f"the request was refused: {exc}"})


@app.exception_handler(store.DatabaseError)
async def _database_error(request: Request, exc: Exception):
    return JSONResponse(status_code=503, content={"detail": "the store is not reachable"})


@app.exception_handler(Exception)
async def _unexpected(request: Request, exc: Exception):
    print(f"UNEXPECTED ERROR on {request.method} {request.url.path}: {type(exc).__name__}: {exc}", file=sys.stderr)
    return JSONResponse(status_code=400, content={"detail": f"the request could not be answered: {type(exc).__name__}"})


@app.get("/health")
async def health():
    ok = store.healthy()
    body = {"status": "ok" if ok else "unhealthy", "store": bool(ok)}
    return JSONResponse(status_code=200 if ok else 503, content=body)


def _include() -> None:
    app.include_router(web_ui.router)
    app.include_router(api_auth.router)
    app.include_router(booking_rules.router)
    app.include_router(files.router)
    app.include_router(audit.router)
    app.include_router(notifications.router)
    app.include_router(api_operations.router)
    app.include_router(reports.router)
    app.include_router(chat.router)
    app.include_router(api_customers.router)
    app.include_router(api_tools.router)
    app.include_router(api_bookings.router)
    app.include_router(api_damage.router)
    app.include_router(documents.router)
    app.include_router(correction_service.router)
    app.include_router(settlement.router)


_include()
