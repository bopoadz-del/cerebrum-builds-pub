"""Latency bench: N concurrent requests to /health, p95 printed in ms."""

from __future__ import annotations

import os
import statistics
import time
from concurrent.futures import ThreadPoolExecutor

N = int(os.getenv("BENCH_N", "200"))


def _one() -> float:
    from fastapi.testclient import TestClient

    from app.main import app

    started = time.perf_counter()
    with TestClient(app) as client:
        response = client.get("/health")
        assert response.status_code in (200, 503)
    return (time.perf_counter() - started) * 1000.0


def main() -> None:
    with ThreadPoolExecutor(max_workers=20) as pool:
        samples = list(pool.map(lambda _: _one(), range(N)))
    ordered = sorted(samples)
    p95 = ordered[min(len(ordered) - 1, int(round(0.95 * (len(ordered) - 1))))]
    print("requests=%d median_ms=%.2f p95_ms=%.2f" % (N, statistics.median(samples), p95))


if __name__ == "__main__":
    main()
