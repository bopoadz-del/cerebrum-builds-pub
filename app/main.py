"""Civil-Works Contracts Administration platform."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse

from app import health, observe
from app.routes import router

ROOT = Path(__file__).resolve().parent
STATIC_INDEX = ROOT / "static" / "index.html"


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Apply the versioned schema before traffic; never create it ad hoc."""
    try:
        from app.migrations import upgrade_head

        upgrade_head()
    except Exception:  # noqa: BLE001 -- /health reports the failure
        pass
    yield


app = FastAPI(
    title="Civil-Works Contracts Administration",
    version="1.0.0",
    lifespan=lifespan,
)
observe.install_observability(app)
app.include_router(router)


@app.get("/health")
def health_route():
    return health.health_response()


@app.get("/")
def index():
    if STATIC_INDEX.is_file():
        return FileResponse(STATIC_INDEX, media_type="text/html")
    return {"ok": True, "service": "Civil-Works Contracts Administration"}
