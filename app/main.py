"""FastAPI application factory for the Carpet Cleaning Booking System."""

from __future__ import annotations

import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Dict

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, PlainTextResponse

from app.health import health_response
from app.observe import install_observability
from app.routes import router

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "app" / "static" / "index.html"

METRICS: Dict[str, float] = {"requests_total": 0, "latency_seconds_sum": 0.0,
                             "errors_total": 0}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    from app.migrations import upgrade_head

    upgrade_head()
    yield


app = FastAPI(title="Carpet Cleaning Booking System", version="1.0.0", lifespan=lifespan)
install_observability(app)


@app.middleware("http")
async def _measure(request: Request, call_next):
    started = time.perf_counter()
    response = await call_next(request)
    METRICS["requests_total"] += 1
    METRICS["latency_seconds_sum"] += time.perf_counter() - started
    if response.status_code >= 500:
        METRICS["errors_total"] += 1
    return response


app.include_router(router)


@app.get("/health")
def health():
    return health_response()


@app.get("/metrics", response_class=PlainTextResponse)
def metrics():
    count = int(METRICS["requests_total"])
    body = [
        "# TYPE requests_total counter",
        "requests_total %d" % count,
        "# TYPE errors_total counter",
        "errors_total %d" % int(METRICS["errors_total"]),
        "# TYPE request_latency_seconds summary",
        "request_latency_seconds_sum %.6f" % METRICS["latency_seconds_sum"],
        "request_latency_seconds_count %d" % count,
    ]
    return PlainTextResponse("\n".join(body) + "\n")


@app.get("/")
def index():
    return FileResponse(str(INDEX), media_type="text/html")
