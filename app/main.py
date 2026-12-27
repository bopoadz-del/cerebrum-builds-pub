"""FastAPI application entry point imported as app.main:app."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.core.errors import install_error_handlers
from app.routers import (
    ask,
    auth,
    cylinders,
    health,
    inspections,
    nonconformances,
    notifications,
    pages,
    pours,
    readings,
    register,
    removals,
    users,
)

_BASE_DIR = Path(__file__).resolve().parent

app = FastAPI(title="CON101", version="1.0.0")
app.mount("/static", StaticFiles(directory=str(_BASE_DIR / "static")), name="static")
app.state.templates = Jinja2Templates(directory=str(_BASE_DIR / "templates"))
install_error_handlers(app)

app.include_router(pages.router)
app.include_router(health.router)
app.include_router(auth.router)
app.include_router(users.router)
app.include_router(pours.router)
app.include_router(inspections.router)
app.include_router(readings.router)
app.include_router(removals.router)
app.include_router(cylinders.router)
app.include_router(nonconformances.router)
app.include_router(notifications.router)
app.include_router(register.router)
app.include_router(ask.router)
