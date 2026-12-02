"""Request metrics, served on GET /metrics.

Counters live in-process; the number and the latency percentiles are measured
from real traffic, not estimated.
"""

from __future__ import annotations

import threading
import time
from statistics import median

_LOCK = threading.Lock()
_COUNT = 0
_LATENCIES: list[float] = []
_MAX_SAMPLES = 2000


def record_latency(seconds: float) -> None:
    global _COUNT
    with _LOCK:
        _COUNT += 1
        _LATENCIES.append(float(seconds))
        if len(_LATENCIES) > _MAX_SAMPLES:
            del _LATENCIES[: len(_LATENCIES) - _MAX_SAMPLES]


def snapshot() -> dict[str, float]:
    with _LOCK:
        samples = list(_LATENCIES)
        count = _COUNT
    ordered = sorted(samples)

    def pct(p: float) -> float:
        if not ordered:
            return 0.0
        index = min(len(ordered) - 1, int(round((p / 100.0) * (len(ordered) - 1))))
        return ordered[index]

    return {
        "request_count": float(count),
        "latency_median_ms": round(median(samples) * 1000.0, 3) if samples else 0.0,
        "latency_p95_ms": round(pct(95) * 1000.0, 3),
    }


def metrics_text() -> str:
    snap = snapshot()
    lines = ["# HELP platform_requests_total Requests answered by this process."]
    lines.append("# TYPE platform_requests_total counter")
    lines.append("platform_requests_total %d" % int(snap["request_count"]))
    lines.append("# TYPE platform_request_latency_ms gauge")
    lines.append('platform_request_latency_ms{quantile="0.5"} %.3f' % snap["latency_median_ms"])
    lines.append('platform_request_latency_ms{quantile="0.95"} %.3f' % snap["latency_p95_ms"])
    return "\n".join(lines) + "\n"


def mount_observability(app) -> None:
    from fastapi import Request
    from fastapi.responses import PlainTextResponse

    @app.middleware("http")
    async def _measure(request: Request, call_next):
        started = time.perf_counter()
        response = await call_next(request)
        record_latency(time.perf_counter() - started)
        return response

    @app.get("/metrics", include_in_schema=False)
    def _metrics() -> PlainTextResponse:
        return PlainTextResponse(metrics_text())
