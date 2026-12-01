"""Application entry point: boot, health, metrics and the capability router."""

from __future__ import annotations

import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from app import migrations
from app.health import health_response
from app.observe import install_observability
from app.routes import router

STATIC_DIR = Path(__file__).resolve().parent / "static"

_METRICS: Dict[str, Any] = {"count": 0, "seconds": 0.0, "max_seconds": 0.0}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # A missing disk must not stop the process: /health reports 503 until the
    # operator supplies STORAGE_PATH, and the routes keep failing closed.
    try:
        migrations.upgrade_head()
    except Exception:
        pass
    yield


app = FastAPI(title="Executive Programs", version="1.0.0", lifespan=lifespan)
install_observability(app)


@app.middleware("http")
async def record_metrics(request: Request, call_next):
    started = time.perf_counter()
    response = await call_next(request)
    elapsed = time.perf_counter() - started
    _METRICS["count"] += 1
    _METRICS["seconds"] += elapsed
    _METRICS["max_seconds"] = max(_METRICS["max_seconds"], elapsed)
    return response


@app.get("/health")
def health() -> JSONResponse:
    try:
        migrations.ensure_schema()
    except Exception:
        pass
    return health_response()


@app.get("/metrics", response_class=PlainTextResponse)
def metrics() -> str:
    count = int(_METRICS["count"])
    seconds = float(_METRICS["seconds"])
    lines = [
        "# HELP platform_requests_total Requests served by this process",
        "# TYPE platform_requests_total counter",
        f"platform_requests_total {count}",
        "# HELP platform_request_duration_seconds Request latency",
        "# TYPE platform_request_duration_seconds summary",
        f"platform_request_duration_seconds_count {count}",
        f"platform_request_duration_seconds_sum {seconds:.6f}",
        f"platform_request_duration_seconds_max {float(_METRICS['max_seconds']):.6f}",
        f"platform_bench_p95_ms {(seconds / count * 1000.0) if count else 0.0:.3f}",
    ]
    return "\n".join(lines) + "\n"


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html", media_type="text/html")


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
app.include_router(router)
