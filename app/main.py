"""Product Platform -- FastAPI application factory and boot path."""

from __future__ import annotations

import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.dispatch import BLOCK_IDS, load_block
from app.health import health_response
from app.migrations import upgrade_head
from app.observe import install_observability
from app.observability import mount_observability
from app.routes import router

_BOOT_LOCK = threading.Lock()
APP_ROOT = Path(__file__).resolve().parent
STATIC_DIR = APP_ROOT / "static"
FRONTEND_DIST = APP_ROOT.parent / "frontend" / "dist"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    with _BOOT_LOCK:
        # A locked block absent from its pinned path is a boot error, never a
        # request-time fallback.
        for block_id in BLOCK_IDS:
            load_block(block_id)
        upgrade_head()
    yield


app = FastAPI(
    title="Product Platform",
    version="1.0.0",
    description="Hybrid Assistant control plane and capability handlers.",
    lifespan=lifespan,
)

install_observability(app)
mount_observability(app)
app.include_router(router)


@app.get("/health")
def health():
    return health_response()


# One UI: the built frontend when the image carries it, else the shipped
# operator console. Both discover capabilities from the live routes.
_UI_DIR = FRONTEND_DIST if (FRONTEND_DIST / "index.html").is_file() else STATIC_DIR
if _UI_DIR.is_dir():
    app.mount("/", StaticFiles(directory=str(_UI_DIR), html=True), name="ui")
