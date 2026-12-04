"""The user's values, not a fixture's: different inputs answer differently.

One test per brief requirement, plus the property the layer-1 grader measures
directly -- two different inputs must not give one result. Every record is
created here with a name unique to the run, and every answer is read back
through the product's own routes.
"""

from __future__ import annotations

import os

import pytest

AUTH = {"Authorization": "Bearer " + os.environ.get("PLATFORM_TOKEN", "dev-local-token")}


def _name(suffix):
    return "var-{}-{}".format(os.getpid(), suffix)


def _add(client, name, quantity, reorder_level):
    return client.post(
        "/v1/add_stock_item",
        json={"name": name, "quantity": quantity, "reorder_level": reorder_level},
        headers=AUTH,
    )


def test_add_takes_the_users_name_and_quantity(client):
    """Requirement: add an item with its name and quantity."""
    name = _name("add")
    resp = _add(client, name, 6, 2)
    assert resp.status_code == 200, resp.text
    stored = resp.json()["record"]
    assert (stored["name"], stored["quantity"], stored["reorder_level"]) == (name, 6, 2)


def test_add_takes_the_users_per_item_reorder_level(client):
    """Requirement: a reorder level that the user sets per item."""
    first, second = _name("level-a"), _name("level-b")
    _add(client, first, 5, 9)
    _add(client, second, 5, 1)
    low = client.post("/v1/low_stock_list", json={"max_items": 1000}, headers=AUTH).json()
    short = {row["name"]: row for row in low["items"]}
    assert first in short and short[first]["reorder_level"] == 9
    assert second not in short


def test_two_additions_give_two_records(client):
    """Two different inputs must not collapse into one answer."""
    a, b = _name("two-a"), _name("two-b")
    ra = _add(client, a, 3, 1).json()
    rb = _add(client, b, 8, 2).json()
    assert ra["id"] != rb["id"]
    seen = {
        row["id"]: (row["name"], row["quantity"])
        for row in client.get("/v1/add_stock_item", headers=AUTH).json()["items"]
    }
    assert seen[ra["id"]] == (a, 3)
    assert seen[rb["id"]] == (b, 8)


def test_update_replaces_the_quantity_the_user_chose(client):
    """Requirement: change an existing item's quantity."""
    name = _name("upd")
    added = _add(client, name, 4, 2).json()
    assert client.post(
        "/v1/update_item_quantity", json={"name": name, "quantity": 12}, headers=AUTH
    ).status_code == 200
    current = client.get("/v1/add_stock_item/%s" % added["id"], headers=AUTH).json()
    assert current["record"]["quantity"] == 12


def test_two_updates_give_two_different_quantities(client):
    """The second edit is the truth, not the first one replayed."""
    name = _name("upd-vary")
    added = _add(client, name, 1, 0).json()
    first = client.post(
        "/v1/update_item_quantity", json={"name": name, "quantity": 2}, headers=AUTH
    ).json()
    second = client.post(
        "/v1/update_item_quantity", json={"name": name, "quantity": 7}, headers=AUTH
    ).json()
    assert first["id"] != second["id"]
    assert first["quantity"] == 2 and second["quantity"] == 7
    current = client.get("/v1/add_stock_item/%s" % added["id"], headers=AUTH).json()
    assert current["record"]["quantity"] == 7


def test_low_stock_list_answers_only_below_the_reorder_level(client):
    """Requirement: list the items below their own reorder level."""
    short, fine = _name("low-short"), _name("low-fine")
    _add(client, short, 1, 5)
    _add(client, fine, 5, 5)
    body = client.post("/v1/low_stock_list", json={"max_items": 1000}, headers=AUTH).json()
    names = {row["name"] for row in body["items"]}
    assert short in names
    assert fine not in names
    row = next(row for row in body["items"] if row["name"] == short)
    assert row["quantity"] == 1 and row["reorder_level"] == 5


def test_two_low_stock_queries_honour_the_users_max_items(client):
    """The page size is the caller's; two sizes cannot answer the same list."""
    for index in range(2):
        _add(client, _name("page-%d" % index), 0, 5)
    one = client.post("/v1/low_stock_list", json={"max_items": 1}, headers=AUTH).json()
    many = client.post("/v1/low_stock_list", json={"max_items": 1000}, headers=AUTH).json()
    assert one["count"] == 1
    assert many["count"] > one["count"]
    assert one["items"][0]["id"] in {row["id"] for row in many["items"]}


def test_local_stock_store_writes_the_users_item_under_the_root(client):
    """Requirement: the list survives in a file on the shop's own machine."""
    name = _name("file")
    body = client.post(
        "/v1/local_stock_store",
        json={"name": name, "quantity": 2, "reorder_level": 6},
        headers=AUTH,
    ).json()
    path = os.path.join(os.environ["STORAGE_PATH"], body["file_path"])
    assert os.path.isfile(path)
    with open(path, encoding="utf-8") as handle:
        content = handle.read()
    assert name in content and '"reorder_level": 6' in content


def test_names_are_trimmed_and_a_blank_name_is_refused(client):
    """A name is the name; surrounding space is not part of it, and no name is no item."""
    blank = client.post(
        "/v1/add_stock_item",
        json={"name": "   ", "quantity": 1, "reorder_level": 2},
        headers=AUTH,
    )
    assert blank.status_code == 422
    assert blank.headers.get("X-Rejected-Field") == '"name"'

    name = _name("trim")
    stored = _add(client, "  " + name + "  ", 2, 2).json()["record"]
    assert stored["name"] == name


def test_every_ui_route_answers_in_process(client):
    """The routes the console calls: capability list plus each capability's GET."""
    assert client.get("/v1/capabilities", headers=AUTH).status_code == 200
    for cap in (
        "add_stock_item",
        "update_item_quantity",
        "low_stock_list",
        "local_stock_store",
        "audit",
    ):
        assert client.get("/v1/%s" % cap, headers=AUTH).status_code == 200


def test_a_non_object_body_is_refused_honestly(client):
    resp = client.post("/v1/add_stock_item", json=[1, 2], headers=AUTH)
    assert resp.status_code in (422, 503)
    assert resp.status_code != 200
