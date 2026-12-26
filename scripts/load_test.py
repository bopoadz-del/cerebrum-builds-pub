#!/usr/bin/env python3
"""Measure latency percentiles and concurrent write success against a RUNNING instance.

The script never starts or stops a server. Point it at a running product:

    LOAD_TEST_EMAIL=site.admin@example.com LOAD_TEST_PASSWORD=... \
        python scripts/load_test.py --base-url http://127.0.0.1:8000

It signs in through the public route, resolves a project, fires the stated number of simultaneous
pour-planning writes (default 100 with 50 concurrent workers), then samples reads and reports the
measured p50/p95/p99 answer times. Nothing is estimated: every percentile is computed from the
observed response times.
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import statistics
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

STATED_SIZE = {
    "concurrent_users": 50,
    "stored_records": 20000,
    "simultaneous_writes": 100,
    "p95_target_ms": 1000.0,
}


def request_json(method: str, url: str, body: dict | None = None, token: str | None = None,
                 timeout: float = 30.0) -> tuple[int, object, float]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            try:
                return resp.status, json.loads(raw.decode("utf-8")), elapsed_ms
            except Exception:
                return resp.status, raw.decode("utf-8", "replace"), elapsed_ms
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception:
            payload = raw.decode("utf-8", "replace")
        return exc.code, payload, elapsed_ms
    except Exception as exc:  # connection refused, timeout
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        return 0, {"error": f"{type(exc).__name__}: {exc}"}, elapsed_ms


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return round(ordered[index], 3)


def summary(values: list[float]) -> dict:
    return {
        "count": len(values),
        "min_ms": round(min(values), 3) if values else 0.0,
        "p50_ms": percentile(values, 50),
        "p95_ms": percentile(values, 95),
        "p99_ms": percentile(values, 99),
        "max_ms": round(max(values), 3) if values else 0.0,
        "mean_ms": round(statistics.fmean(values), 3) if values else 0.0,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default=os.getenv("LOAD_TEST_URL", "http://127.0.0.1:8000"))
    parser.add_argument("--email", default=os.getenv("LOAD_TEST_EMAIL", ""))
    parser.add_argument("--password", default=os.getenv("LOAD_TEST_PASSWORD", ""))
    parser.add_argument("--project-id", default=os.getenv("LOAD_TEST_PROJECT_ID", ""))
    parser.add_argument("--users", type=int, default=STATED_SIZE["concurrent_users"])
    parser.add_argument("--writes", type=int, default=STATED_SIZE["simultaneous_writes"])
    parser.add_argument("--read-samples", type=int, default=200)
    parser.add_argument("--p95-target-ms", type=float, default=STATED_SIZE["p95_target_ms"])
    parser.add_argument("--strict", action="store_true", help="exit non-zero when measured p95 exceeds the target")
    parser.add_argument("--json-out", default="", help="optional path to write the measured report")
    args = parser.parse_args(argv)

    base = args.base_url.rstrip("/")
    report: dict = {
        "base_url": base,
        "measured_at": datetime.now(timezone.utc).isoformat(),
        "stated_size": STATED_SIZE,
        "p95_target_ms": args.p95_target_ms,
        "measured": True,
    }
    if not args.email or not args.password:
        report["error"] = "sign-in credentials are required (--email/--password or LOAD_TEST_EMAIL/LOAD_TEST_PASSWORD)"
        print(json.dumps(report, indent=2))
        return 2

    status, login, latency = request_json("POST", f"{base}/api/auth/login",
                                          {"email": args.email, "password": args.password})
    if status != 200 or not isinstance(login, dict) or not login.get("access_token"):
        report["error"] = f"sign-in failed with HTTP {status}"
        report["login_reply"] = login
        print(json.dumps(report, indent=2))
        return 3
    token = login["access_token"]

    project_id = args.project_id
    if not project_id:
        status, projects, _ = request_json("GET", f"{base}/api/projects", token=token)
        if status == 200 and isinstance(projects, dict) and projects.get("projects"):
            project_id = projects["projects"][0]["project_id"]
    if not project_id:
        report["error"] = "no project is available; pass --project-id or create one through the product"
        print(json.dumps(report, indent=2))
        return 4
    report["project_id"] = project_id

    status, health, health_ms = request_json("GET", f"{base}/health")
    report["health"] = {"http_status": status, "body": health, "latency_ms": round(health_ms, 3)}

    # ---- simultaneous writes at the stated size ----
    def plan_one(i: int) -> tuple[int, dict | object, float]:
        payload = {
            "project_id": project_id,
            "element_name": f"Load test wall {i}",
            "location": "Load test bay",
            "drawing_ref": "LOAD-S-001",
            "spec_ref": "Load test",
            "concrete_grade": "C30/37",
            "shape": "rectangular",
            "length_m": 4,
            "width_m": 0.3,
            "thickness_m": 2,
            "element_count": 1,
            "waste_percent": 5,
            "idempotency_key": f"load-{secrets.token_hex(8)}-{i}",
        }
        return request_json("POST", f"{base}/api/pours", payload, token=token)

    write_started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=max(1, args.users)) as pool:
        results = list(pool.map(plan_one, range(args.writes)))
    write_elapsed_s = time.perf_counter() - write_started

    write_latencies = [ms for _, _, ms in results]
    successes = [body for code, body, _ in results if code == 200 and isinstance(body, dict) and body.get("pour_id")]
    failures = [{"http_status": code, "body": body} for code, body, _ in results if code != 200]
    ids = [body["pour_id"] for body in successes]
    report["writes"] = {
        "requested": args.writes,
        "concurrent_workers": args.users,
        "succeeded": len(successes),
        "failed": len(failures),
        "unique_ids": len(set(ids)),
        "all_succeeded_with_own_id": len(successes) == args.writes and len(set(ids)) == len(ids),
        "wall_time_s": round(write_elapsed_s, 3),
        "throughput_per_s": round(len(successes) / write_elapsed_s, 2) if write_elapsed_s > 0 else 0.0,
        "latency": summary(write_latencies),
    }
    if failures:
        report["writes"]["failure_samples"] = failures[:5]

    # ---- concurrent read samples ----
    read_latencies: list[float] = []
    read_statuses: dict[str, int] = {}
    if ids:
        read_targets = [ids[i % len(ids)] for i in range(args.read_samples)]

        def read_one(pour_id: str) -> tuple[int, float]:
            code, _, ms = request_json("GET", f"{base}/api/pours/{pour_id}", token=token)
            return code, ms

        with ThreadPoolExecutor(max_workers=max(1, args.users)) as pool:
            reads = list(pool.map(read_one, read_targets))
        read_latencies = [ms for _, ms in reads]
        for code, _ in reads:
            read_statuses[str(code)] = read_statuses.get(str(code), 0) + 1
        report["reads"] = {
            "samples": args.read_samples,
            "concurrent_workers": args.users,
            "status_counts": read_statuses,
            "latency": summary(read_latencies),
        }

    measured_p95 = max(
        report["writes"]["latency"]["p95_ms"],
        (report.get("reads") or {}).get("latency", {}).get("p95_ms", 0.0),
    )
    report["measured_p95_ms"] = measured_p95
    report["p95_met"] = measured_p95 <= args.p95_target_ms
    report["percentiles_measured_not_estimated"] = True

    text = json.dumps(report, indent=2, sort_keys=True)
    print(text)
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as handle:
            handle.write(text + "\n")

    if len(successes) != args.writes or len(set(ids)) != len(ids):
        return 5
    if args.strict and measured_p95 > args.p95_target_ms:
        return 6
    return 0


if __name__ == "__main__":
    sys.exit(main())
