"""Page, health and metrics routes."""
from __future__ import annotations

import os
import uuid
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse

from .. import metrics
from ..config import get_settings
from ..store import store

router = APIRouter()
STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


@router.get("/")
async def page() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html", media_type="text/html; charset=utf-8")


def _data_dir_writable() -> bool:
    settings = get_settings()
    try:
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        probe = settings.data_dir / f".write_probe_{uuid.uuid4().hex}"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True
    except Exception:
        return False


@router.get("/health")
async def health() -> JSONResponse:
    writable = _data_dir_writable()
    st = store()
    h = st.health()
    healthy = bool(writable and h.get("healthy"))
    body = {
        "status": "healthy" if healthy else "unhealthy",
        "store": "ok" if h.get("healthy") else "unreachable",
        "data_dir": "writable" if writable else "not writable",
    }
    return JSONResponse(status_code=200 if healthy else 503, content=body)


@router.get("/metrics")
async def metrics_route(request: Request):
    snap = metrics.snapshot()
    accept = request.headers.get("accept") or ""
    if "text/plain" in accept.lower() and "application/json" not in accept.lower():
        return PlainTextResponse(snap["prometheus"], media_type="text/plain; version=0.0.4")
    return {"metrics": snap["prometheus"]}
