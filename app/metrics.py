"""Request count and latency for GET /metrics."""

from __future__ import annotations

import threading
import time
from typing import Dict

_COUNTS: Dict[str, int] = {}
_LATENCY_TOTAL = 0.0
_LATENCY_COUNT = 0
_LOCK = threading.Lock()


class MetricsMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        global _LATENCY_TOTAL, _LATENCY_COUNT
        started = time.perf_counter()
        status_holder = {"code": 500}

        async def send_wrapper(message):
            if message.get("type") == "http.response.start":
                status_holder["code"] = int(message.get("status", 500))
            await send(message)

        await self.app(scope, receive, send_wrapper)
        elapsed = time.perf_counter() - started
        key = "%s %s %s" % (scope.get("method"), scope.get("path"), status_holder["code"])
        with _LOCK:
            _COUNTS[key] = _COUNTS.get(key, 0) + 1
            _LATENCY_TOTAL += elapsed
            _LATENCY_COUNT += 1


def render() -> str:
    with _LOCK:
        counts = dict(_COUNTS)
        total = _LATENCY_TOTAL
        count = _LATENCY_COUNT
    lines = [
        "# HELP platform_requests_total Requests served, by method/path/status.",
        "# TYPE platform_requests_total counter",
    ]
    for key in sorted(counts):
        method, path, code = (key.split(" ") + ["", "", ""])[:3]
        lines.append(
            'platform_requests_total{method="%s",path="%s",status="%s"} %d'
            % (method, path, code, counts[key])
        )
    lines.append("# HELP platform_request_duration_seconds Request latency.")
    lines.append("# TYPE platform_request_duration_seconds summary")
    lines.append("platform_request_duration_seconds_count %d" % count)
    lines.append("platform_request_duration_seconds_sum %.6f" % total)
    return "\n".join(lines) + "\n"
