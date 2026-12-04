"""FastAPI application factory for Stock List.

Boot runs the one Alembic migration (0001 -> head) against the mounted disk,
so the schema exists before the first request. /health is the Factory's
fail-closed health module; /metrics comes from app.observability.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse

from app import health, migrations, observe, observability
from app.routes import router as product_router

STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    migrations.upgrade_head()
    yield


def create_app() -> FastAPI:
    application = FastAPI(
        title="Stock List",
        description="A single-user stock list for one small retail shop.",
        version="1.0.0",
        lifespan=lifespan,
    )
    observe.install_observability(application)
    observability.mount_observability(application)
    application.include_router(product_router)

    @application.get("/health")
    def health_route():
        return health.health_response()

    @application.get("/", include_in_schema=False)
    def index():
        target = STATIC_DIR / "index.html"
        if not target.is_file():
            return FileResponse(STATIC_DIR / "index.html")
        return FileResponse(target, media_type="text/html")

    return application


app = create_app()
