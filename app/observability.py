"""Metrics for the booted platform: request count and latency.

Mounted once from app.main. The numbers come from a middleware that times
every HTTP request, so /metrics reports what the process actually served.
"""

from __future__ import annotations

import threading
import time
from typing import List

from fastapi import FastAPI, Request


class _Metrics:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.requests = 0
        self.errors = 0
        self.durations: List[float] = []

    def observe(self, seconds: float, status: int) -> None:
        with self._lock:
            self.requests += 1
            if status >= 500:
                self.errors += 1
            self.durations.append(float(seconds))
            if len(self.durations) > 5000:
                self.durations = self.durations[-5000:]

    def snapshot(self) -> dict:
        with self._lock:
            values = sorted(self.durations)
            count = len(values)
            total = sum(values)
            p95 = values[min(count - 1, int(count * 0.95))] if count else 0.0
            return {
                "ok": True,
                "requests": self.requests,
                "errors": self.errors,
                "latency_ms": {
                    "count": count,
                    "avg": round((total / count) * 1000.0, 3) if count else 0.0,
                    "p95": round(p95 * 1000.0, 3),
                    "max": round(values[-1] * 1000.0, 3) if count else 0.0,
                },
            }


METRICS = _Metrics()


def mount_observability(app: FastAPI) -> None:
    @app.middleware("http")
    async def _timed(request: Request, call_next):
        started = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            METRICS.observe(time.perf_counter() - started, status)

    @app.get("/metrics")
    def metrics() -> dict:
        return METRICS.snapshot()
