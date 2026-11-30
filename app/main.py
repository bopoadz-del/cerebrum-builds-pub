"""Delivery Service Platform — FastAPI application factory.

Boot runs the migrations (the schema is alembic's), observability is the
Factory's app.observe module, and /health is app.health's fail-closed
report. Importing this module with an empty environment must not fail:
nothing deploy-time is read until a request or the lifespan runs.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from app import metrics
from app.health import health_response
from app.observe import install_observability
from app.routes import router

PRODUCT_NAME = "Delivery Service Platform"
_STATIC = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    from app.migrations import upgrade_head

    upgrade_head()
    yield


app = FastAPI(title=PRODUCT_NAME, version="1.0.0", lifespan=lifespan)
app.add_middleware(metrics.MetricsMiddleware)
install_observability(app)
app.include_router(router)


@app.get("/health")
def health():
    return health_response()


@app.get("/metrics")
def metrics_endpoint():
    return PlainTextResponse(metrics.render())


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(_STATIC / "index.html", media_type="text/html")


if _STATIC.is_dir():
    app.mount("/static", StaticFiles(directory=str(_STATIC)), name="static")


def _populate_domain_ops() -> None:
    """Give the S12 drill the first capability's spec (idempotent)."""
    try:
        from app import domain_ops
        from app.models import domain_ops_spec
    except Exception:
        return
    if not domain_ops.SPECS:
        domain_ops.SPECS[""] = domain_ops_spec()


_populate_domain_ops()
