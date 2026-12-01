#!/usr/bin/env python3
"""A small latency bench over the booted app's health route."""

from __future__ import annotations

import os
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main() -> int:
    os.environ.setdefault("STORAGE_PATH", str(Path(__file__).resolve().parents[1] / "data"))
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as client:
        samples = []
        for _ in range(60):
            started = time.perf_counter()
            response = client.get("/health")
            samples.append((time.perf_counter() - started) * 1000.0)
            if response.status_code != 200:
                print("health answered", response.status_code)
                return 1
        samples.sort()
        p95 = samples[int(len(samples) * 0.95) - 1]
        print(f"p50={statistics.median(samples):.2f}ms p95={p95:.2f}ms")
        return 0 if p95 < 500.0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
