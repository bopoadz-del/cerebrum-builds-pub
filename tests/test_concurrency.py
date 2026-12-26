"""Concurrency, replay safety, atomic numbering and measured latency at the stated size."""
from __future__ import annotations

import math
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from zoneinfo import ZoneInfo


def _local_today(tz_name: str = "Europe/London"):
    return datetime.now(ZoneInfo(tz_name)).date()


def _p95(values: list[float]) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    index = max(0, min(len(ordered) - 1, int(round(0.95 * (len(ordered) - 1)))))
    return ordered[index]


def _ready_to_close_pour(world) -> str:
    p2 = world.project2_id
    run = world.started_pour(p2, contractor="contractor", engineer="engineer")
    pour_id = run["pour_id"]
    world.ok(world.post(f"/api/pours/{pour_id}/finish", who="contractor",
                        json={"finished_at": world.now_iso(), "volume_poured_m3": 16.8}))
    today = _local_today()
    world.ok(world.post(f"/api/pours/{pour_id}/cylinder-tests", who="contractor", json={
        "grade": "C30/37", "specimen_type": "cylinder",
        "samples": [
            {"age_days": 28, "sampling_date": (today - timedelta(days=30)).isoformat(), "specimens": [
                {"failure_load_kn": 560, "diameter_mm": 150, "height_mm": 300},
                {"failure_load_kn": 548, "diameter_mm": 150, "height_mm": 300}]},
            {"age_days": 28, "sampling_date": (today - timedelta(days=29)).isoformat(), "specimens": [
                {"failure_load_kn": 493, "diameter_mm": 150, "height_mm": 300},
                {"failure_load_kn": 493, "diameter_mm": 150, "height_mm": 300}]},
            {"age_days": 28, "sampling_date": (today - timedelta(days=28)).isoformat(), "specimens": [
                {"failure_load_kn": 576, "diameter_mm": 150, "height_mm": 300},
                {"failure_load_kn": 576, "diameter_mm": 150, "height_mm": 300}]},
        ]}))
    acceptance = world.ok(world.post(f"/api/pours/{pour_id}/strength-acceptance", who="engineer", json={}))
    assert acceptance["status"] == "accepted"
    ready = world.ok(world.get(f"/api/pours/{pour_id}/closeout-readiness", who="engineer"))
    assert ready["can_close"] is True
    return pour_id


def test_100_simultaneous_writes_all_succeed_with_their_own_stored_id(world, client):
    p2 = world.project2_id
    before = world.ok(world.get("/api/pours", who="admin"))["count"]
    headers = world.auth("contractor")

    def write_one(i: int) -> tuple[int, object]:
        response = client.post("/api/pours", headers=headers, json=world.pour_payload(
            p2, element_name=f"Concurrent wall {i}-{uuid.uuid4().hex[:6]}",
            idempotency_key=f"concurrent-write-{uuid.uuid4().hex}-{i}"))
        try:
            body = response.json()
        except Exception:
            body = response.text
        return response.status_code, body

    with ThreadPoolExecutor(max_workers=50) as pool:
        results = list(pool.map(write_one, range(100)))
    statuses = [code for code, _ in results]
    assert all(code == 200 for code in statuses), \
        f"not all writes succeeded: {[r for r in results if r[0] != 200][:3]}"
    ids = [body["pour_id"] for _, body in results]
    assert len(ids) == 100 and len(set(ids)) == 100
    after = world.ok(world.get("/api/pours", who="admin"))
    assert after["count"] == before + 100
    stored_ids = {p["pour_id"] for p in after["pours"]}
    assert set(ids) <= stored_ids
    # Each stored record carries its own planned volume and formula result.
    for body in [body for _, body in results][:5]:
        read = world.ok(world.get(f"/api/pours/{body['pour_id']}", who="contractor"))
        assert read["pour_id"] == body["pour_id"]
        assert read["net_planned_volume_m3"] == 16.8
    audit = world.ok(world.get("/api/audit", who="admin", params={"verify": "true", "limit": 50}))
    assert audit["verified"] is True


def test_double_press_with_same_idempotency_key_does_the_work_once(world, client):
    p2 = world.project2_id
    # Pour planning: sequential repeat then two callers at once.
    key = f"pour-key-{uuid.uuid4().hex}"
    payload = world.pour_payload(p2, idempotency_key=key)
    before = world.ok(world.get("/api/pours", who="admin"))["count"]
    first = world.ok(client.post("/api/pours", headers=world.auth("contractor"), json=payload))
    second = world.ok(client.post("/api/pours", headers=world.auth("contractor"), json=payload))
    assert first["pour_id"] == second["pour_id"]
    assert world.ok(world.get("/api/pours", who="admin"))["count"] == before + 1

    key2 = f"pour-race-{uuid.uuid4().hex}"
    payload2 = world.pour_payload(p2, idempotency_key=key2)

    def press() -> tuple[int, dict]:
        response = client.post("/api/pours", headers=world.auth("contractor"), json=payload2)
        return response.status_code, response.json()

    with ThreadPoolExecutor(max_workers=2) as pool:
        both = list(pool.map(lambda _: press(), range(2)))
    assert [code for code, _ in both] == [200, 200]
    assert both[0][1]["pour_id"] == both[1][1]["pour_id"]
    assert world.ok(world.get("/api/pours", who="admin"))["count"] == before + 2

    # Inspection request numbering with one idempotency key: same IR number, single stored request.
    pour_id = first["pour_id"]
    ir_key = f"ir-key-{uuid.uuid4().hex}"
    body = {"activity": "Pour wall", "location": "L1", "drawing_ref": "S-101", "spec_ref": "Spec",
            "requested_at": world.future_iso(72), "checks": ["cover"], "signatory": "Eng",
            "points": [{"description": "Cover", "point_type": "hold", "criterion": "40 mm"}],
            "idempotency_key": ir_key}
    ir1 = world.ok(client.post(f"/api/pours/{pour_id}/inspection-requests", headers=world.auth("contractor"), json=body))
    ir2 = world.ok(client.post(f"/api/pours/{pour_id}/inspection-requests", headers=world.auth("contractor"), json=body))
    assert ir1["ir_id"] == ir2["ir_id"] and ir1["ir_number"] == ir2["ir_number"]

    # NCR creation with one idempotency key: same NCR number, one record.
    ncr_key = f"ncr-key-{uuid.uuid4().hex}"
    today = _local_today().isoformat()
    ncr_body = {"pour_id": pour_id, "location": "L1", "requirement_quoted": "r", "observation_date": today,
                "observation_text": "o", "defect_type": "Void", "work_type": f"Key test {uuid.uuid4().hex[:5]}",
                "supplier_name": "S", "idempotency_key": ncr_key}
    ncr1 = world.ok(client.post("/api/nonconformances", headers=world.auth("engineer"), json=ncr_body))
    ncr2 = world.ok(client.post("/api/nonconformances", headers=world.auth("engineer"), json=ncr_body))
    assert ncr1["ncr_id"] == ncr2["ncr_id"] and ncr1["ncr_number"] == ncr2["ncr_number"]

    # Close pressed twice with the same key: one closure, same reply; a different key is refused telling state.
    closeable = _ready_to_close_pour(world)
    close_key = f"close-key-{uuid.uuid4().hex}"
    close_body = {"note": "closing", "idempotency_key": close_key}
    close1 = world.ok(client.post(f"/api/pours/{closeable}/close", headers=world.auth("engineer"), json=close_body))
    close2 = world.ok(client.post(f"/api/pours/{closeable}/close", headers=world.auth("engineer"), json=close_body))
    assert close1["closeout_id"] == close2["closeout_id"]
    other_key = client.post(f"/api/pours/{closeable}/close", headers=world.auth("engineer"),
                            json={"note": "again", "idempotency_key": f"close-other-{uuid.uuid4().hex}"})
    assert other_key.status_code == 409
    assert "already closed" in other_key.json()["detail"].lower()


def test_concurrent_numbering_ir_and_ncr_unique_and_inside_one_transaction(world, client):
    p2 = world.project2_id
    admin_headers = world.auth("admin")
    pours = [world.plan_pour(p2, who="contractor")["pour_id"] for _ in range(10)]

    def make_ir(pour_id: str):
        response = client.post(f"/api/pours/{pour_id}/inspection-requests", headers=admin_headers, json={
            "activity": "Concurrent IR", "location": "L1", "drawing_ref": "S-1", "spec_ref": "Spec",
            "requested_at": world.future_iso(72), "checks": ["cover"], "signatory": "Eng",
            "points": [{"description": "Cover", "point_type": "hold", "criterion": "40 mm"}]})
        return response.status_code, response.json()

    with ThreadPoolExecutor(max_workers=10) as pool:
        ir_results = list(pool.map(make_ir, pours))
    assert all(code == 200 for code, _ in ir_results), [r for r in ir_results if r[0] != 200]
    numbers = [body["ir_number"] for _, body in ir_results]
    assert len(set(numbers)) == 10
    numeric = sorted(int(n[3:]) for n in numbers)
    assert numeric == list(range(numeric[0], numeric[0] + 10))
    assert len({body["ir_id"] for _, body in ir_results}) == 10

    today = _local_today().isoformat()

    def make_ncr(pour_id: str):
        response = client.post("/api/nonconformances", headers=admin_headers, json={
            "pour_id": pour_id, "location": "L1", "requirement_quoted": "r", "observation_date": today,
            "observation_text": "concurrent", "defect_type": "Cold joint",
            "work_type": f"Concurrent {uuid.uuid4().hex[:6]}", "supplier_name": f"S-{uuid.uuid4().hex[:6]}"})
        return response.status_code, response.json()

    with ThreadPoolExecutor(max_workers=10) as pool:
        ncr_results = list(pool.map(make_ncr, pours))
    assert all(code == 200 for code, _ in ncr_results), [r for r in ncr_results if r[0] != 200]
    ncr_numbers = [body["ncr_number"] for _, body in ncr_results]
    assert len(set(ncr_numbers)) == 10
    year = ncr_numbers[0].split("-")[1]
    assert all(n.startswith(f"NCR-{year}-") for n in ncr_numbers)
    seq = sorted(int(n.rsplit("-", 1)[1]) for n in ncr_numbers)
    assert seq == list(range(seq[0], seq[0] + 10))
    # Every number can be read back by its record id.
    for _, body in ncr_results:
        read = world.ok(client.get(f"/api/nonconformances/{body['ncr_id']}", headers=admin_headers))
        assert read["ncr_number"] == body["ncr_number"]


def test_of_two_callers_at_once_one_done_and_the_other_told_how_it_stands(world, client):
    p2 = world.project2_id
    pour = world.plan_pour(p2, who="contractor")
    ir = world.create_ir(pour["pour_id"], who="contractor")
    engineer_headers = world.auth("engineer")
    admin_headers = world.auth("admin")

    # Two inspection results at the same moment: one recorded, the other refused with the state, never a 500.
    def record(result: str, who_headers: dict):
        response = client.post(f"/api/inspection-requests/{ir['ir_id']}/result", headers=who_headers,
                               json={"result": result, "condition_note": "cover needs making good" if result == "CONDITIONAL" else None})
        return response.status_code, response.json()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(record, "ACCEPTED", engineer_headers),
                   pool.submit(record, "CONDITIONAL", admin_headers)]
        results = [future.result() for future in futures]
    statuses = sorted(code for code, _ in results)
    assert statuses == [200, 409], results
    loser = [body for code, body in results if code == 409][0]
    assert "result is already recorded" in loser["detail"]
    read_ir = world.ok(client.get(f"/api/inspection-requests/{ir['ir_id']}", headers=engineer_headers))
    assert read_ir["status"] in ("ACCEPTED", "CONDITIONAL")
    assert len(read_ir["result_history"]) == 1

    # Two closers at the same moment on a ready pour: one closure, the other told it is already closed.
    closeable = _ready_to_close_pour(world)
    client_headers = world.auth("client")

    def close(who_headers: dict):
        response = client.post(f"/api/pours/{closeable}/close", headers=who_headers, json={"note": "closing"})
        return response.status_code, response.json()

    with ThreadPoolExecutor(max_workers=2) as pool:
        close_results = list(pool.map(close, [engineer_headers, admin_headers]))
    codes = sorted(code for code, _ in close_results)
    assert 200 in codes and any(code in (200, 409) for code in codes)
    assert all(code in (200, 409) for code in codes), close_results
    read_closed = world.ok(client.get(f"/api/pours/{closeable}", headers=engineer_headers))
    assert read_closed["status"] == "closed" and read_closed["closure_id"]
    loser_close = [body for code, body in close_results if code == 409]
    if loser_close:
        assert "already closed" in loser_close[0]["detail"].lower()

    # Two NCR transitions at the same moment to the same next status: replay-safe, one trail entry.
    ncr = world.ok(client.post("/api/nonconformances", headers=engineer_headers, json={
        "pour_id": pour["pour_id"], "location": "L1", "requirement_quoted": "r",
        "observation_date": _local_today().isoformat(), "observation_text": "race",
        "defect_type": "Void", "work_type": f"Race {uuid.uuid4().hex[:5]}", "supplier_name": "S"}))

    def step(who_headers: dict):
        response = client.post(f"/api/nonconformances/{ncr['ncr_id']}/transition", headers=who_headers,
                               json={"target_status": "ACKNOWLEDGED", "note": "acknowledged"})
        return response.status_code, response.json()

    with ThreadPoolExecutor(max_workers=2) as pool:
        step_results = list(pool.map(step, [client_headers, admin_headers]))
    assert all(code in (200, 409) for code, _ in step_results), step_results
    assert any(code == 200 for code, _ in step_results)
    read_ncr = world.ok(client.get(f"/api/nonconformances/{ncr['ncr_id']}", headers=engineer_headers))
    assert read_ncr["status"] == "ACKNOWLEDGED"
    assert len([h for h in read_ncr["status_history"] if h["to_status"] == "ACKNOWLEDGED"]) == 1


def test_measured_p95_latency_at_the_stated_size_is_reported_not_estimated(world, client):
    p2 = world.project2_id
    # Ensure there are records to read, then measure 100 reads from 50 concurrent callers.
    pours = [world.plan_pour(p2, who="contractor")["pour_id"] for _ in range(5)]
    headers = world.auth("contractor")
    targets = [pours[i % len(pours)] for i in range(100)]

    def read_one(pour_id: str) -> tuple[int, float]:
        started = time.perf_counter()
        response = client.get(f"/api/pours/{pour_id}", headers=headers)
        return response.status_code, (time.perf_counter() - started) * 1000.0

    with ThreadPoolExecutor(max_workers=50) as pool:
        results = list(pool.map(read_one, targets))
    assert all(code == 200 for code, _ in results)
    latencies = [ms for _, ms in results]
    measured_p95 = _p95(latencies)
    assert len(latencies) == 100
    assert all(ms > 0 for ms in latencies)
    # The stated target is 1.0 s; the measured (never estimated) 95th percentile is held to it.
    assert measured_p95 <= 1000.0, f"measured p95 {measured_p95:.1f} ms exceeds the 1.0 s target"
    # The metrics endpoint reports the measured percentiles from requests it actually served,
    # as Prometheus-compatible text in the plan's "metrics" field.
    metrics_body = world.ok(world.get("/metrics", who="admin"))
    assert isinstance(metrics_body["metrics"], str)
    assert "pour_requests_total" in metrics_body["metrics"]
    total_line = [l for l in metrics_body["metrics"].splitlines() if l.startswith("pour_requests_total ")][0]
    assert int(total_line.split()[-1]) > 100
    assert 'pour_request_latency_ms{quantile="0.95"}' in metrics_body["metrics"]
