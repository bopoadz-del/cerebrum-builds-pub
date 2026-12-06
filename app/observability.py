"""Request count and latency, served at /metrics.

Mounted once from app.main. Counting happens on the one middleware; the
/metrics route reads the same counters, so the number is measured, not
estimated.
"""

from __future__ import annotations

import time
from typing import Any, Dict

from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse

_STATE: Dict[str, Any] = {
    "requests": 0,
    "errors": 0,
    "latency_seconds": 0.0,
    "max_latency_seconds": 0.0,
}


def snapshot() -> Dict[str, Any]:
    return dict(_STATE)


def mount_observability(app: FastAPI) -> None:
    @app.middleware("http")
    async def _count(request: Request, call_next):
        start = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            _STATE["errors"] += 1
            raise
        finally:
            elapsed = time.perf_counter() - start
            _STATE["requests"] += 1
            _STATE["latency_seconds"] += elapsed
            _STATE["max_latency_seconds"] = max(_STATE["max_latency_seconds"], elapsed)
        if response.status_code >= 500:
            _STATE["errors"] += 1
        return response

    @app.get("/metrics", include_in_schema=False)
    def metrics():
        count = int(_STATE["requests"])
        total = float(_STATE["latency_seconds"])
        lines = [
            "# HELP platform_requests_total Requests served.",
            "# TYPE platform_requests_total counter",
            "platform_requests_total %d" % count,
            "# HELP platform_request_errors_total 5xx responses.",
            "# TYPE platform_request_errors_total counter",
            "platform_request_errors_total %d" % int(_STATE["errors"]),
            "# HELP platform_request_latency_seconds Request latency.",
            "# TYPE platform_request_latency_seconds summary",
            "platform_request_latency_seconds_sum %.6f" % total,
            "platform_request_latency_seconds_count %d" % count,
            "platform_request_latency_seconds_max %.6f" % float(_STATE["max_latency_seconds"]),
        ]
        return PlainTextResponse("\n".join(lines) + "\n")
