"""The importable app.main:app.

Mounts the page, assets, API and public routes, initialises schema on the
store setting, serves files with safe headers and retries waiting notices.
"""

from __future__ import annotations

import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app import config, db, money, notify
from app.routes_audit import router as audit_router
from app.routes_auth import router as auth_router
from app.routes_board import router as board_router
from app.routes_bookings import router as bookings_router
from app.routes_chat import router as chat_router
from app.routes_corrections import router as corrections_router
from app.routes_customers import router as customers_router
from app.routes_damages import router as damages_router
from app.routes_documents import router as documents_router
from app.routes_files import router as files_router
from app.routes_health import router as health_router
from app.routes_hires import router as hires_router
from app.routes_notify import router as notify_router
from app.routes_page import router as page_router
from app.routes_public import router as public_router
from app.routes_repairs import router as repairs_router
from app.routes_reports import router as reports_router
from app.routes_staff import router as staff_router
from app.routes_tools import router as tools_router
from app.routes_waivers import router as waivers_router


def _retry_waiting_notices() -> None:
    """Send again what a restart left waiting, never twice."""
    try:
        database = db.get_db()
        rows = database.read("notification_outbox", {"state": "waiting"}, order="id", limit=50)
    except Exception:  # noqa: BLE001 - the store may be away at boot
        return
    for row in rows:
        try:
            notify.attempt_send(row["shop_id"], row["notice_id"], timeout=2.0)
        except Exception:  # noqa: BLE001
            continue


@asynccontextmanager
async def _lifespan(app: FastAPI):
    try:
        db.get_db()
    except Exception:  # noqa: BLE001 - health reports an unreachable store instead of failing to boot
        pass
    threading.Thread(target=_retry_waiting_notices, daemon=True).start()
    yield


app = FastAPI(title="HireDesk", version="1.0.0", lifespan=_lifespan)


@app.exception_handler(money.MoneySettingError)
async def _money_setting_error(request: Request, exc: money.MoneySettingError):
    return JSONResponse(status_code=503, content={"detail": f"Money setting '{exc.setting}' is not set"})


@app.exception_handler(money.MoneySettingMissing)
async def _money_setting_missing(request: Request, exc: Exception):
    message = str(exc) or "PLATFORM_TAX_RATE is not set"
    setting = message.split(" is not set")[0].strip() or "PLATFORM_TAX_RATE"
    return JSONResponse(status_code=503, content={"detail": f"Money setting '{setting}' is not set"})


for router in (
    health_router,
    page_router,
    public_router,
    auth_router,
    staff_router,
    customers_router,
    files_router,
    tools_router,
    repairs_router,
    bookings_router,
    hires_router,
    damages_router,
    waivers_router,
    corrections_router,
    documents_router,
    notify_router,
    board_router,
    reports_router,
    chat_router,
    audit_router,
):
    app.include_router(router)

# Initialise the schema for the store setting currently in the environment.
# Initialise the schema for the store setting currently in the environment.
config.apply_platform_defaults()
try:
    db.get_db()
except Exception:  # noqa: BLE001 - an unreachable store is reported by /health
    pass
