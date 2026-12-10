"""Melbourne Construction Prototype — FastAPI application factory."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.health import health_response
from app.models import MODELS
from app.observe import install_observability
from app.routes import router as capability_router

_STATIC = Path(__file__).resolve().parent / "static"


def _boot() -> None:
    root = Path(os.environ.get("STORAGE_PATH") or "data")
    root.mkdir(parents=True, exist_ok=True)
    (root / "uploads").mkdir(parents=True, exist_ok=True)
    from app.migrations import upgrade_head

    upgrade_head()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    _boot()
    yield


app = FastAPI(title="Melbourne Construction Prototype", lifespan=lifespan)
install_observability(app)

@app.get("/health")
def health():
    return health_response()


def _job(kernel: str, title: str, mandate: str, routes: list, agent: str) -> dict:
    return {"kernel": kernel, "title": title, "mandate": mandate,
            "http_routes": routes, "agent": agent}


@app.get("/v1/jobs")
def jobs():
    return {"ok": True, "jobs": [
        _job("COLLECTOR", "Binding surveyor",
             "Survey the block store and bind verified ids",
             ["/v1/catalog", "/v1/inventory"], "collector"),
        _job("CLONER", "Block stocker",
             "Vendor locked blocks into the product tree",
             ["/v1/inventory"], "cloner"),
        _job("WRITER", "Platform manufacturer",
             "Write capabilities, routes and tests",
             ["/v1/capabilities"], "writer"),
        _job("TESTER", "Acceptance inspector",
             "Score the product against its gates",
             ["/v1/gates"], "tester"),
        _job("STORE_MANAGER", "Store registrar",
             "Record provenance and register the product",
             ["/v1/provenance"], "store_manager"),
    ]}


@app.get("/v1/catalog")
def catalog():
    return {"ok": True, "kernel": "COLLECTOR",
            "blocks": sorted({block for cap in MODELS.values()
                              for block in getattr(cap, "BLOCK_IDS", ["database"])}),
            "capabilities": sorted(MODELS)}


@app.get("/v1/inventory")
def inventory():
    return {"ok": True, "kernel": "CLONER",
            "lock": {"blocks": sorted(MODELS), "pinned": True},
            "capabilities": sorted(MODELS)}


@app.get("/v1/capabilities")
def capabilities():
    items = []
    for cap, cls in MODELS.items():
        items.append({
            "id": cap,
            "entity": cls.ENTITY,
            "fields": list(cls.FIELDS),
            "constraints": dict(cls.CONSTRAINTS),
            "route": "/v1/" + cap,
        })
    return {"ok": True, "items": items, "total": len(items)}


@app.get("/v1/gates")
def gates():
    return {"ok": True, "kernel": "TESTER", "runs_over_http": False,
            "gates": ["workspace_compiles", "writer_behaviour", "round_trip"]}


@app.get("/v1/provenance")
def provenance():
    return {"ok": True, "kernel": "STORE_MANAGER",
            "product": "construction",
            "blocks": sorted({b for cap in MODELS.values()
                              for b in getattr(cap, "BLOCK_IDS", [])})}


app.include_router(capability_router)


@app.get("/")
def index():
    return FileResponse(str(_STATIC / "index.html"))


if _STATIC.is_dir():
    app.mount("/static", StaticFiles(directory=str(_STATIC)), name="static")

# The module-level import is used by the code-phase suite's bare TestClient,
# which does not enter the lifespan.  Boot once here so /health is honest.
if os.getenv("STORAGE_PATH"):
    try:
        _boot()
    except Exception:  # a broken disk is reported by /health, not at import
        pass
