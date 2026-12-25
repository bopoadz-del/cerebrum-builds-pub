"""Fleet101 FastAPI application.

Assembles every route module, the open page and health routes, the JSON error envelope,
lazy schema initialisation (through app.db on first use) and the notification worker, which
is started once per process. Nothing is served as a bare server error: every refusal carries
its reason and offending field where one applies.
"""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import (
    audit_adapter, auth, bookings, chat, chat_index, config, contracts, corrections, db,
    disputes, fleet, history, invoices, locations, maintenance, notification_worker,
    notifications, page, payments, pdf, rates, users,
)
from .block_runner import BlockError
from .errors import ProductError

logger = logging.getLogger("fleet101")

app = FastAPI(title="Fleet101", docs_url=None, redoc_url=None, openapi_url=None)

for _router in (
    page.router, auth.router, users.router, fleet.router, locations.router, maintenance.router,
    rates.router, bookings.router, disputes.router, contracts.router, invoices.router, pdf.router,
    payments.router, notifications.router, chat.router, chat_index.router, history.router,
    corrections.router, audit_adapter.router,
):
    app.include_router(_router)


@app.exception_handler(ProductError)
async def _product_error(_request: Request, exc: ProductError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content=exc.body())


@app.exception_handler(BlockError)
async def _block_error(_request: Request, exc: BlockError) -> JSONResponse:
    return JSONResponse(status_code=503, content={"error": str(exc), "detail": str(exc), "reason": exc.reason})


@app.exception_handler(config.ConfigError)
async def _config_error(_request: Request, exc: config.ConfigError) -> JSONResponse:
    return JSONResponse(status_code=503, content={"error": str(exc), "detail": str(exc), "reason": str(exc)})


@app.exception_handler(RequestValidationError)
async def _validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
    errors = exc.errors() or []
    first = errors[0] if errors else {}
    loc = [str(p) for p in (first.get("loc") or []) if p not in ("body", "query", "path", "header")]
    field = loc[-1] if loc else "request"
    message = f"{field}: {first.get('msg') or 'is not valid'}"
    return JSONResponse(status_code=422, content={"error": message, "detail": message, "reason": message, "field": field})


@app.exception_handler(StarletteHTTPException)
async def _http_error(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
    detail = exc.detail if isinstance(exc.detail, str) else "the request could not be completed"
    return JSONResponse(status_code=exc.status_code, content={"error": detail, "detail": detail, "reason": detail})


@app.exception_handler(Exception)
async def _unhandled(_request: Request, exc: Exception) -> JSONResponse:
    logger.exception("unhandled error")
    message = "the request could not be completed"
    return JSONResponse(status_code=500, content={"error": message, "detail": message, "reason": message})


@app.get("/health")
def health() -> dict[str, object]:
    ok, reason = db.health()
    out: dict[str, object] = {"status": "healthy" if ok else "unhealthy", "database": bool(ok)}
    if not ok:
        out["detail"] = reason
    return out


# Start the notification worker once per process (a daemon thread; it never serves HTTP).
notification_worker.start_worker()
