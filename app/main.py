"""CON101 FastAPI application: page, static files, health and all API routers."""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import config, errors
from . import db as dbmod
from .adapters import database as database_adapter
from .routes import ROUTERS

BASE_DIR = Path(__file__).resolve().parent
TEMPLATES = BASE_DIR / "templates"
STATIC = BASE_DIR / "static"

config.validate_startup()

app = FastAPI(title="CON101", version="1.0.0", docs_url=None, redoc_url=None, openapi_url=None)
errors.register_handlers(app)

# Create the product tables as soon as the module loads, so a fresh empty DATA_DIR is ready
# before the first request without waiting for a startup event.
try:
    dbmod.ensure_initialized()
except Exception:
    pass

for router in ROUTERS:
    app.include_router(router)


@app.on_event("startup")
def _startup() -> None:
    try:
        dbmod.ensure_initialized()
    except Exception:
        # An unreachable store must not stop the product from answering its health route.
        pass


@app.get("/health")
def health() -> JSONResponse:
    result = database_adapter.health()
    status_code = 200 if result.get("healthy") else 503
    return JSONResponse(status_code=status_code, content={
        "status": result.get("status"),
        "database": result.get("database"),
        "healthy": bool(result.get("healthy")),
    })


@app.get("/", response_class=HTMLResponse)
def index_page() -> HTMLResponse:
    html = (TEMPLATES / "index.html").read_text(encoding="utf-8")
    return HTMLResponse(content=html, status_code=200)


@app.get("/static/app.js")
def static_js() -> Response:
    content = (STATIC / "app.js").read_text(encoding="utf-8")
    return Response(content=content, media_type="application/javascript")


@app.get("/static/app.css")
def static_css() -> Response:
    content = (STATIC / "app.css").read_text(encoding="utf-8")
    return Response(content=content, media_type="text/css")


app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")
