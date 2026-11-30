"""Request count and latency metrics at /metrics."""

from __future__ import annotations

import time
from collections import deque

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import PlainTextResponse


class _Metrics(BaseHTTPMiddleware):
    def __init__(self, app):
        super().__init__(app)
        self.count = 0
        self.latencies = deque(maxlen=2000)

    async def dispatch(self, request: Request, call_next):
        started = time.perf_counter()
        try:
            return await call_next(request)
        finally:
            self.latencies.append(time.perf_counter() - started)
            self.count += 1


def mount_observability(app) -> None:
    metrics = _Metrics(app)

    def endpoint():
        values = sorted(metrics.latencies)
        p95 = values[int(len(values) * 0.95) - 1] if values else 0.0
        body = (
            "# HELP platform_requests_total Requests served\n"
            "platform_requests_total %d\n"
            "platform_request_latency_seconds_p95 %.6f\n"
        ) % (metrics.count, p95)
        return PlainTextResponse(body)

    app.add_middleware(_Metrics)
    app.add_api_route("/metrics", endpoint, methods=["GET"], name="metrics")
