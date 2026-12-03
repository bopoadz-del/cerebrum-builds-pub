"""FastAPI application for the Construction Commercial Management Platform."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles

from app.health import health_response
from app.observe import install_observability
from app.observability import mount_observability
from app.routers import admin, capabilities

ROOT = Path(__file__).resolve().parents[1]
STATIC_DIR = Path(__file__).resolve().parent / "static"

logger = logging.getLogger("platform.startup")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Apply the schema at boot; /health reports a failure, serving continues."""
    try:
        from app.migrations import upgrade_head

        upgrade_head()
    except Exception as exc:  # reported by /health, never a silent ok
        logger.warning("migration at boot failed: %s: %s", type(exc).__name__, exc)
    yield


app = FastAPI(
    title="Construction Commercial Management Platform",
    version="1.0.0",
    lifespan=lifespan,
)
install_observability(app)
mount_observability(app)


@app.get("/health")
def health():
    return health_response()


@app.get("/favicon.ico")
def favicon():
    return Response(status_code=204)


app.include_router(admin.router)
app.include_router(capabilities.router)

if STATIC_DIR.is_dir():
    app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="console")
