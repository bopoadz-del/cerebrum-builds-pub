"""Request metrics mounted on the platform app."""

from __future__ import annotations

import time
from collections import defaultdict
from typing import Any, Dict

from fastapi import Request
from fastapi.responses import JSONResponse

_STATE: Dict[str, Any] = {"requests": 0, "total_latency_ms": 0.0, "by_path": defaultdict(int)}


def mount_observability(app) -> None:
    @app.middleware("http")
    async def _metrics(request: Request, call_next):
        started = time.perf_counter()
        response = await call_next(request)
        elapsed = (time.perf_counter() - started) * 1000.0
        _STATE["requests"] += 1
        _STATE["total_latency_ms"] += elapsed
        _STATE["by_path"][request.url.path] += 1
        return response

    @app.get("/metrics")
    def metrics() -> JSONResponse:
        count = int(_STATE["requests"])
        total = float(_STATE["total_latency_ms"])
        body = {
            "ok": True,
            "requests": count,
            "request_count": count,
            "latency_ms_total": round(total, 3),
            "latency_ms_avg": round(total / count, 3) if count else 0.0,
            "by_path": dict(_STATE["by_path"]),
        }
        return JSONResponse(content=body)
