"""The UI's wiring: every route the operator surfaces call is real and answers.

The brief's UI rule is explicit -- a console that lists routes it never calls
is a facade. This walks the frontend modules' source for the routes they
fetch, proves each is a route of this product, and calls it in process
through the app's test client.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MODULES = ROOT / "frontend" / "src" / "modules"

CAPABILITIES = [
    "add_stock_item",
    "update_item_quantity",
    "low_stock_list",
    "local_stock_store",
    "audit",
]
KNOWN = {"/v1/" + cap for cap in CAPABILITIES} | {"/v1/capabilities", "/health"}

AUTH = {"Authorization": "Bearer " + os.environ.get("PLATFORM_TOKEN", "dev-local-token")}

def _sample(cap: str, name: str) -> dict:
    if cap == "add_stock_item" or cap == "local_stock_store":
        return {"name": name, "quantity": 2, "reorder_level": 3}
    if cap == "update_item_quantity":
        return {"name": name, "quantity": 1}
    if cap == "audit":
        return {"action": "log", "event": "ui.wire", "resource_type": "stock_item"}
    return {}


def _ensure_item(client, name: str = "ui-wire-item", quantity: int = 2, reorder_level: int = 3) -> None:
    client.post(
        "/v1/add_stock_item",
        json={"name": name, "quantity": quantity, "reorder_level": reorder_level},
        headers=AUTH,
    )


def _routes_called_by_ui() -> set[str]:
    """Every capability route a module posts to, whether it spells the
    prefix (``/v1/<cap>``) or uses the shared ``API`` constant."""
    routes: set[str] = set()
    for path in sorted(MODULES.glob("*.tsx")):
        text = path.read_text(encoding="utf-8")
        for cap in CAPABILITIES:
            if '"/%s"' % cap in text or "/v1/%s" % cap in text:
                routes.add("/v1/" + cap)
        if "/v1/capabilities" in text:
            routes.add("/v1/capabilities")
        if 'fetch("/health")' in text:
            routes.add("/health")
    return routes


def test_every_ui_route_is_a_real_capability_route():
    called = _routes_called_by_ui()
    assert called, "no UI module calls a route"
    assert called <= KNOWN, sorted(called - KNOWN)


def test_every_capability_is_rendered_by_the_command_center_and_chat():
    text = (MODULES / "command_center.tsx").read_text(encoding="utf-8")
    chat = (MODULES / "operational_chat.tsx").read_text(encoding="utf-8")
    for cap in CAPABILITIES:
        assert f'"/{cap}"' in text or f"/v1/{cap}" in text, cap
    assert "/add_stock_item" in chat and "/low_stock_list" in chat


def test_every_ui_route_answers_in_process(client):
    assert client.get("/health").status_code == 200
    assert client.get("/v1/capabilities", headers=AUTH).status_code == 200
    for cap in CAPABILITIES:
        listed = client.get("/v1/" + cap, headers=AUTH)
        assert listed.status_code == 200, (cap, listed.text)
        name = "ui-wire-%s-%s" % (cap, os.getpid())
        if cap == "update_item_quantity":
            _ensure_item(client, name)
        posted = client.post("/v1/" + cap, json=_sample(cap, name), headers=AUTH)
        assert posted.status_code == 200, (cap, posted.text)
        assert posted.json().get("ok") is True, (cap, posted.text)


@pytest.mark.parametrize("cap", CAPABILITIES)
def test_ui_can_read_back_what_it_wrote(client, cap):
    name = "ui-wire-read-%s-%s" % (cap, os.getpid())
    if cap == "update_item_quantity":
        _ensure_item(client, name)
    posted = client.post("/v1/" + cap, json=_sample(cap, name), headers=AUTH)
    assert posted.status_code == 200, posted.text
    body = posted.json()
    assert body["id"] == body["record"]["id"]
    got = client.get("/v1/%s/%s" % (cap, body["id"]), headers=AUTH)
    assert got.status_code == 200, got.text
    assert got.json()["record"]["id"] == body["id"]


def test_resident_engineer_renders_the_capabilities_it_is_declared_for():
    """The on-call screen is a working surface, not a label list.

    It must carry a control bound to each capability it declares, and every
    one of those controls must call that capability's real route.
    """
    text = (MODULES / "resident_engineer.tsx").read_text(encoding="utf-8")
    for cap in CAPABILITIES:
        assert f'data-capability="{cap}"' in text, f"no control bound to {cap}"
        assert f'"/v1/{cap}"' in text, f"{cap} control calls no real route"
    # The three brief features are each a real control on this screen.
    assert 'onSubmit={addItem}' in text          # add an item
    assert 'onSubmit={(event) => setQuantity(event, item)}' in text  # change a quantity
    assert 'onClick={evaluateLowStock}' in text  # list the short items
