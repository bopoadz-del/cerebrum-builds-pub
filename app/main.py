"""Building Maintenance Platform — Dubai.  FastAPI product entry point (app.main:app)."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import IntegrityError, OperationalError, SQLAlchemyError

from app import config
from app.adapters import database_adapter as db
from app.errors import ApiError, api_error_handler
from app import worker as worker_module

log = logging.getLogger(__name__)
STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Boot-safe: an unreachable store must not crash startup; /health reports it.
    try:
        db.init_db()
    except Exception as exc:  # noqa: BLE001
        log.warning("the store could not be initialised at startup: %s", exc)
    try:
        worker_module.start_worker()
    except Exception:  # noqa: BLE001
        log.exception("the in-process worker could not start")
    try:
        yield
    finally:
        worker_module.stop_worker()


app = FastAPI(
    title="Building Maintenance Platform — Dubai",
    version="1.0.0",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)
app.add_exception_handler(ApiError, api_error_handler)


def _field_from_constraint(exc: IntegrityError) -> tuple[str | None, str]:
    text = str(getattr(exc, "orig", exc))
    mapping = [
        ("uq_building_code", "code", "another building of this customer already has this code"),
        ("buildings.tenant_id, buildings.code", "code", "another building of this customer already has this code"),
        ("uq_work_order_no", "work_order_no", "another work order of this customer already has this number"),
        ("work_orders.tenant_id, work_orders.work_order_no", "work_order_no", "another work order of this customer already has this number"),
        ("uq_invoice_no", "invoice_no", "another invoice of this customer already has this invoice number"),
        ("invoices.tenant_id, invoices.invoice_no", "invoice_no", "another invoice of this customer already has this invoice number"),
        ("uq_part_code", "code", "another part of this customer already has this code"),
        ("parts.tenant_id, parts.code", "code", "another part of this customer already has this code"),
        ("uq_store_code", "code", "another store of this customer already has this code"),
        ("stores.tenant_id, stores.code", "code", "another store of this customer already has this code"),
        ("uq_commitment_ref", "commitment_ref", "another commitment of this customer already has this reference"),
        ("budget_commitments.tenant_id, budget_commitments.commitment_ref", "commitment_ref", "another commitment of this customer already has this reference"),
        ("uq_user_profiles_email", "email", "this e-mail is already registered"),
        ("user_profiles.email", "email", "this e-mail is already registered"),
        ("uq_stock_level", "store_id", "this part already has a stock level in this store"),
        ("stock_levels.tenant_id, stock_levels.part_id, stock_levels.store_id", "store_id", "this part already has a stock level in this store"),
        ("uq_notification_dedupe", None, "this notice was already raised"),
    ]
    for name, field, message in mapping:
        if name in text:
            return field, message
    return None, "the change conflicted with an existing record; nothing was stored"


@app.exception_handler(IntegrityError)
async def integrity_handler(_request: Request, exc: IntegrityError) -> JSONResponse:
    field, message = _field_from_constraint(exc)
    body = {"detail": message, "message": message}
    if field:
        body["field"] = field
    return JSONResponse(status_code=422 if field else 409, content=body)


@app.exception_handler(OperationalError)
async def operational_handler(_request: Request, exc: OperationalError) -> JSONResponse:
    text = str(exc).lower()
    if "locked" in text or "busy" in text or "could not serialize" in text:
        message = "another change was in the way; nothing was saved, please try again"
        return JSONResponse(status_code=409, content={"detail": message, "message": message})
    message = "the store is not available right now"
    return JSONResponse(status_code=503, content={"detail": message, "message": message})


@app.exception_handler(SQLAlchemyError)
async def sqlalchemy_handler(_request: Request, exc: SQLAlchemyError) -> JSONResponse:
    message = "the store could not complete the request"
    return JSONResponse(status_code=503, content={"detail": message, "message": message})


@app.exception_handler(RequestValidationError)
async def validation_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
    errors = exc.errors()
    field = None
    if errors:
        loc = errors[0].get("loc") or ()
        parts = [str(x) for x in loc if x not in ("body", "query", "path", "header")]
        field = parts[-1] if parts else None
    message = "a required field is missing or has an invalid value" + (f": {field}" if field else "")
    body = {"detail": message, "message": message}
    if field:
        body["field"] = field
    return JSONResponse(status_code=422, content=body)


@app.get("/health")
def health():
    ok, message = db.health()
    body = {
        "status": "healthy" if ok else "unhealthy",
        "database": bool(ok),
        "message": message,
    }
    return JSONResponse(status_code=200 if ok else 503, content=body)


# Mount static assets and include every planned router.
if STATIC_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

from app.routers import (  # noqa: E402
    pages, auth, users, owners_buildings, contractors, work_orders, files,
    stock, imports_budgets, budgets, invoices, reports, alerts, qa, audit,
    corrections,
)

app.include_router(pages.router)
app.include_router(auth.router)
app.include_router(users.router)
app.include_router(owners_buildings.router)
app.include_router(contractors.router)
app.include_router(work_orders.router)
app.include_router(files.router)
app.include_router(stock.router)
app.include_router(imports_budgets.router)
app.include_router(budgets.router)
app.include_router(invoices.router)
app.include_router(reports.router)
app.include_router(alerts.router)
app.include_router(qa.router)
app.include_router(audit.router)
app.include_router(corrections.router)
