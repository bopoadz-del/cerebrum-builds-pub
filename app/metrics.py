"""Request count and measured answer-time percentiles, exposed for monitoring."""
from __future__ import annotations

import threading
import time
from collections import Counter, deque
from typing import Any

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

_LOCK = threading.Lock()
_TOTAL = 0
_STATUS: Counter[str] = Counter()
_PATHS: Counter[str] = Counter()
_LATENCIES_MS: deque[float] = deque(maxlen=10000)
_ERRORS = 0


def _percentile(sorted_values: list[float], pct: float) -> float:
    if not sorted_values:
        return 0.0
    idx = int(round((pct / 100.0) * (len(sorted_values) - 1)))
    idx = max(0, min(idx, len(sorted_values) - 1))
    return round(sorted_values[idx], 3)


def record(path: str, status_code: int, elapsed_ms: float) -> None:
    global _TOTAL, _ERRORS
    with _LOCK:
        _TOTAL += 1
        _PATHS[path] += 1
        _STATUS[str(status_code)] += 1
        _LATENCIES_MS.append(elapsed_ms)
        if status_code >= 500:
            _ERRORS += 1


def snapshot() -> dict[str, Any]:
    with _LOCK:
        values = sorted(_LATENCIES_MS)
        data = {
            "request_count": _TOTAL,
            "error_count": _ERRORS,
            "status_counts": dict(_STATUS),
            "by_path": dict(_PATHS),
            "latency_ms": {
                "count": len(values),
                "min": round(values[0], 3) if values else 0.0,
                "p50": _percentile(values, 50),
                "p95": _percentile(values, 95),
                "p99": _percentile(values, 99),
                "max": round(values[-1], 3) if values else 0.0,
            },
        }
    lines = [
        "# HELP pour_requests_total Total HTTP requests handled",
        "# TYPE pour_requests_total counter",
        f"pour_requests_total {data['request_count']}",
        "# HELP pour_request_errors_total HTTP 5xx responses",
        "# TYPE pour_request_errors_total counter",
        f"pour_request_errors_total {data['error_count']}",
        "# HELP pour_request_latency_ms Measured HTTP answer time in milliseconds",
        "# TYPE pour_request_latency_ms summary",
        f"pour_request_latency_ms{{quantile=\"0.5\"}} {data['latency_ms']['p50']}",
        f"pour_request_latency_ms{{quantile=\"0.95\"}} {data['latency_ms']['p95']}",
        f"pour_request_latency_ms{{quantile=\"0.99\"}} {data['latency_ms']['p99']}",
    ]
    data["prometheus"] = "\n".join(lines) + "\n"
    return data


def reset() -> None:
    global _TOTAL, _ERRORS
    with _LOCK:
        _TOTAL = 0
        _ERRORS = 0
        _STATUS.clear()
        _PATHS.clear()
        _LATENCIES_MS.clear()


class MetricsMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        started = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            return response
        finally:
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            record(request.url.path, status_code, elapsed_ms)
