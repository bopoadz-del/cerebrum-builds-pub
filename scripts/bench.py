#!/usr/bin/env python3
"""Measure 200 in-process requests and print p95 latency.

No server is started and no port is bound: TestClient drives the app in the
same process. The number is measured (perf_counter), never estimated.
"""

from __future__ import annotations

import os
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("STORAGE_PATH", tempfile.mkdtemp(prefix="bench-"))
os.environ.setdefault("PLATFORM_TOKEN", "bench-" + str(os.getpid()))

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.migrations import upgrade_head  # noqa: E402

N = 200


def main() -> int:
    upgrade_head()
    headers = {"Authorization": "Bearer " + os.environ["PLATFORM_TOKEN"]}
    samples = []
    with TestClient(app) as client:
        client.get("/health")
        for _ in range(N):
            started = time.perf_counter()
            response = client.get("/v1/capabilities", headers=headers)
            samples.append((time.perf_counter() - started) * 1000.0)
            if response.status_code != 200:
                print("request failed: HTTP %s" % response.status_code)
                return 1
    samples.sort()
    index = min(len(samples) - 1, max(0, int(round(0.95 * (len(samples) - 1)))))
    p95 = samples[index]
    print("requests=%d p50_ms=%.2f p95_ms=%.2f max_ms=%.2f" % (
        len(samples), statistics.median(samples), p95, samples[-1]
    ))
    print("p95_ms=%.2f" % p95)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
