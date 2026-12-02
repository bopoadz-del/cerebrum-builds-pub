"""The platform app: health, metrics, the capability routes and the console.

Boot applies the schema (alembic upgrade head) and switches SQLite to WAL;
``/health`` is the Factory-shipped fail-closed evaluation, never a body of
this module's own.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from starlette.staticfiles import StaticFiles

from app import health, migrations
from app.kernel_bridge import install_domain_ops
from app.observe import install_observability
from app.observability import mount_observability
from app.routers import router

ROOT = Path(__file__).resolve().parents[1]
STATIC_DIR = Path(__file__).resolve().parent / "static"
INDEX_FILE = STATIC_DIR / "index.html"


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    migrations.upgrade_head()
    install_domain_ops()
    yield


app = FastAPI(
    title="Executive-programs education platform",
    version="1.0.0",
    lifespan=lifespan,
)

install_observability(app)
mount_observability(app)
install_domain_ops()

app.include_router(router)


@app.get("/health")
def health_route():
    return health.health_response()


@app.get("/", include_in_schema=False)
def index():
    if INDEX_FILE.is_file():
        return FileResponse(str(INDEX_FILE), media_type="text/html")
    return JSONResponse(
        status_code=503,
        content={"ok": False, "error": "the console has not been built"},
    )


if STATIC_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
