"""Delivery Service Platform application factory."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

import os

from fastapi import FastAPI
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from app import health, observe, routes
from app.migrations import upgrade_head
from app.observability import mount_observability

STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    upgrade_head()
    yield


def create_app() -> FastAPI:
    api = FastAPI(
        title="Delivery Service Platform",
        version="1.0.0",
        lifespan=lifespan,
    )
    observe.install_observability(api)
    mount_observability(api)
    api.include_router(routes.router)

    @api.get("/health")
    def health_endpoint() -> Response:
        code, body = health.evaluate_health()
        # Credentials are part of readiness: without the platform token every
        # tenant-scoped request fails closed, so the process is not ready even
        # when its disk and schema are. Name the variable, never the value.
        token = (os.getenv("PLATFORM_TOKEN") or "").strip()
        body["checks"].append(
            {
                "name": "credentials",
                "ok": bool(token),
                "detail": "PLATFORM_TOKEN set" if token else "PLATFORM_TOKEN unset",
            }
        )
        if not token:
            code = 503
            body["ok"] = False
            body["status"] = "not_ready"
        return JSONResponse(status_code=code, content=body)

    if STATIC_DIR.is_dir():
        api.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="console")
    return api


app = create_app()
