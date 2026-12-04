"""Stock List's own tests: one per requirement the brief states."""

from __future__ import annotations

import os

import pytest

AUTH = {"Authorization": "Bearer " + os.environ.get("PLATFORM_TOKEN", "dev-local-token")}
TENANT_B = {"Authorization": "Bearer " + os.environ.get("PLATFORM_TOKEN_B", "dev-local-token-b")}


def _add(client, name, quantity, reorder_level):
    return client.post(
        "/v1/add_stock_item",
        json={"name": name, "quantity": quantity, "reorder_level": reorder_level},
        headers=AUTH,
    )


def test_add_item_with_name_and_quantity_persists(client):
    name = "req-add-{}".format(os.getpid())
    resp = _add(client, name, 7, 3)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["ok"] is True
    assert body["record"]["name"] == name
    assert body["record"]["quantity"] == 7
    assert body["record"]["reorder_level"] == 3
    assert body["id"] == body["record"]["id"]
    got = client.get("/v1/add_stock_item/%s" % body["id"], headers=AUTH)
    assert got.status_code == 200
    assert got.json()["record"]["quantity"] == 7


def test_duplicate_name_never_forks_the_quantity(client):
    name = "req-dup-{}".format(os.getpid())
    first = _add(client, name, 4, 2).json()
    same = _add(client, name, 4, 2).json()
    assert same["ok"] is True
    assert same["record"]["quantity"] == first["record"]["quantity"]
    assert same["record"]["reorder_level"] == first["record"]["reorder_level"]
    conflict = _add(client, name, 9, 2)
    assert conflict.status_code == 409
    assert conflict.json()["ok"] is False


def test_update_item_quantity_replaces_in_place(client):
    name = "req-upd-{}".format(os.getpid())
    added = _add(client, name, 5, 2).json()
    resp = client.post(
        "/v1/update_item_quantity",
        json={"name": name, "quantity": 11},
        headers=AUTH,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["ok"] is True
    current = client.get("/v1/add_stock_item/%s" % added["id"], headers=AUTH).json()
    assert current["record"]["quantity"] == 11


def test_update_unknown_item_is_refused(client):
    resp = client.post(
        "/v1/update_item_quantity",
        json={"name": "req-missing-{}".format(os.getpid()), "quantity": 3},
        headers=AUTH,
    )
    assert resp.status_code == 404
    assert resp.json()["ok"] is False


def test_low_stock_uses_each_items_own_reorder_level(client):
    prefix = "req-low-{}".format(os.getpid())
    _add(client, prefix + "-short", 1, 4)
    _add(client, prefix + "-ok", 10, 4)
    resp = client.post("/v1/low_stock_list", json={"max_items": 100}, headers=AUTH)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    names = {row["name"] for row in body["items"]}
    assert prefix + "-short" in names
    assert prefix + "-ok" not in names
    short = next(row for row in body["items"] if row["name"] == prefix + "-short")
    assert short["quantity"] == 1
    assert short["reorder_level"] == 4


def test_reorder_level_is_per_item(client):
    prefix = "req-per-{}".format(os.getpid())
    _add(client, prefix + "-a", 2, 1)  # not short
    _add(client, prefix + "-b", 2, 5)  # short at its own level
    body = client.post("/v1/low_stock_list", json={"max_items": 100}, headers=AUTH).json()
    names = {row["name"] for row in body["items"]}
    assert prefix + "-b" in names
    assert prefix + "-a" not in names


def test_local_stock_store_writes_a_file_and_answers(client):
    name = "req-local-{}".format(os.getpid())
    resp = client.post(
        "/v1/local_stock_store",
        json={"name": name, "quantity": 3, "reorder_level": 1},
        headers=AUTH,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["ok"] is True
    assert body["file_path"].startswith("tenants/")
    path = os.path.join(os.environ["STORAGE_PATH"], body["file_path"])
    assert os.path.isfile(path)
    with open(path, encoding="utf-8") as handle:
        assert name in handle.read()


def test_audit_logs_through_the_block(client):
    resp = client.post(
        "/v1/audit",
        json={"action": "log", "event": "req-audit", "resource_type": "stock_item"},
        headers=AUTH,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["ok"] is True


def test_audit_is_scoped_to_the_calling_tenant(client):
    marker = "req-audit-a-{}".format(os.getpid())
    event = "req-audit-scope-{}".format(os.getpid())
    logged = client.post(
        "/v1/audit",
        json={"action": "log", "event": event, "details": marker},
        headers=AUTH,
    )
    assert logged.status_code == 200
    other = client.post(
        "/v1/audit",
        json={"action": "export", "event": event},
        headers=TENANT_B,
    )
    assert other.status_code == 200
    assert marker not in str(other.json().get("audit_entry"))


def test_unknown_audit_action_is_refused(client):
    resp = client.post(
        "/v1/audit",
        json={"action": "__not_in_contract__", "event": "req-audit"},
        headers=AUTH,
    )
    assert resp.status_code == 422


def test_missing_required_field_is_422(client):
    resp = client.post("/v1/add_stock_item", json={"quantity": 1}, headers=AUTH)
    assert resp.status_code == 422


def test_unauthenticated_request_is_401(client):
    resp = client.post("/v1/add_stock_item", json={})
    assert resp.status_code == 401


def test_other_tenant_cannot_read_the_record(client):
    added = _add(client, "req-tenant-{}".format(os.getpid()), 1, 1).json()
    resp = client.get("/v1/add_stock_item/%s" % added["id"], headers=TENANT_B)
    assert resp.status_code == 404


def test_health_is_fail_closed_shape(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["ok"] is True


@pytest.mark.parametrize(
    "capability",
    ["add_stock_item", "update_item_quantity", "low_stock_list", "local_stock_store", "audit"],
)
def test_capability_list_route_answers(client, capability):
    resp = client.get("/v1/" + capability, headers=AUTH)
    assert resp.status_code == 200
    assert isinstance(resp.json()["items"], list)


def test_add_stock_item_answer_is_computed_from_the_item(client):
    """The answer carries the item's own reorder evaluation, not just an echo."""
    name = "req-eval-{}".format(os.getpid())
    short = _add(client, name + "-short", 1, 5).json()
    assert short["stock_status"] == "below_reorder"
    assert short["shortfall"] == 4
    assert short["item_key"] == (name + "-short").lower()
    fine = _add(client, name + "-fine", 6, 5).json()
    assert fine["stock_status"] == "at_or_above_reorder"
    assert fine["shortfall"] == 0


def test_update_quantity_reevaluates_the_items_own_reorder_level(client):
    name = "req-updeval-{}".format(os.getpid())
    _add(client, name, 9, 4)
    body = client.post(
        "/v1/update_item_quantity", json={"name": name, "quantity": 2}, headers=AUTH
    ).json()
    assert body["previous_quantity"] == 9
    assert body["quantity"] == 2
    assert body["stock_status"] == "below_reorder"
    assert body["shortfall"] == 2


def test_low_stock_answer_is_taken_as_of_the_requested_timestamp(client):
    body = client.post(
        "/v1/low_stock_list",
        json={"as_of": "2026-09-03T10:00:00", "max_items": 2},
        headers=AUTH,
    ).json()
    assert body["as_of_date"] == "2026-09-03"
    assert body["limit"] == 2
    assert isinstance(body["items_checked"], int)
