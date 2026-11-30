"""Construction Machine Hire Fleet Operations Platform."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app import jobs
from app.block_inputs import LOCKED_BLOCKS
from app.dispatch import load_block
from app.health import health_response
from app.routes import router as capability_router
from app.security import principal_from

STATIC = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(application: FastAPI):
    from app.migrations import upgrade_head

    upgrade_head()
    for block_id in LOCKED_BLOCKS:
        load_block(block_id)
    yield


app = FastAPI(
    title="Construction Machine Hire Fleet Operations Platform",
    version="1.0.0",
    lifespan=lifespan,
)

from app.observe import install_observability

install_observability(app)
try:
    from app.observability import mount_observability

    mount_observability(app)
except ImportError:
    pass

app.include_router(capability_router)


@app.get("/health")
def health():
    return health_response()


@app.get("/v1/jobs")
def list_jobs(request: Request, principal=Depends(principal_from)):
    return {"ok": True, "jobs": jobs.JOBS}


@app.get("/v1/catalog")
def catalog(request: Request, principal=Depends(principal_from)):
    return {"ok": True, "kernel": "COLLECTOR", "blocks": [b for b in LOCKED_BLOCKS]}


@app.get("/v1/inventory")
def inventory(request: Request, principal=Depends(principal_from)):
    return {"ok": True, "kernel": "CLONER", "lock": "blocks.lock.json",
            "blocks": LOCKED_BLOCKS, "capabilities": jobs.CAPABILITIES}


@app.get("/v1/capabilities")
def capabilities(request: Request, principal=Depends(principal_from)):
    return {"ok": True, "items": jobs.capability_items()}


@app.get("/v1/gates")
def gates(request: Request, principal=Depends(principal_from)):
    return {"ok": True, "kernel": "TESTER", "runs_over_http": False,
            "gates": ["boot", "gates", "round_trip", "writer_behaviour", "ui_end_to_end"]}


@app.get("/v1/provenance")
def provenance(request: Request, principal=Depends(principal_from)):
    return {"ok": True, "kernel": "STORE_MANAGER", "product_id": "construction",
            "revision": "0001_baseline", "capabilities": list(jobs.MODELS)}


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


if STATIC.is_dir():
    app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")
