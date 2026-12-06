"""Each capability's answer must move with the fields the caller sent.

The Store's Layer-1 mutant replaces one field at a time and expects the
answer to change. These tests exercise the same property directly: two
different records must not produce the same answer payload.
"""

from __future__ import annotations

import pytest

from app.actions import audit as audit_handler
from app.actions import config as config_handler
from app.actions import email as email_handler
from app.actions import webhook as webhook_handler


CASES = [
    (
        "audit",
        audit_handler,
        {"event": "login", "category": "auth", "resource_type": "user", "resource_id": "u-1", "details": "first"},
        {"event": "export", "category": "data_access", "resource_type": "report", "resource_id": "r-9", "details": "second"},
    ),
    (
        "config",
        config_handler,
        {"block": "chat", "key": "max_tokens", "value": "1024", "scope": "platform"},
        {"block": "vector", "key": "dimension", "value": "384", "scope": "tenant"},
    ),
    (
        "email",
        email_handler,
        {"to": "guest@example.com", "subject": "first", "body": "alpha"},
        {"to": "second@example.com", "subject": "second", "body": "beta"},
    ),
    (
        "webhook",
        webhook_handler,
        {"name": "orders", "url": "https://example.com/a", "event": "order.created", "payload": "a"},
        {"name": "invoices", "url": "https://example.com/b", "event": "invoice.paid", "payload": "b"},
    ),
]


@pytest.mark.parametrize("capability_id,handler,first,second", CASES)
def test_answer_moves_with_every_field(capability_id, handler, first, second):
    one = handler.handle(dict(first))
    two = handler.handle(dict(second))
    assert one["ok"] is True, one
    assert two["ok"] is True, two
    assert one["result"] != two["result"]
    # Mutating any single field must change the answer too: never a constant.
    for name, value in second.items():
        mutated = dict(first)
        mutated[name] = value
        changed = handler.handle(mutated)
        assert changed["result"] != one["result"], (capability_id, name)


def test_config_distinguishes_set_get_and_get_all():
    set_answer = config_handler.handle(
        {"block": "chat", "key": "max_tokens", "value": "2048", "scope": "tenant"}
    )
    assert set_answer["result"]["action"] == "set"
    assert set_answer["result"]["config"]["set"] is True

    get_answer = config_handler.handle({"block": "chat", "key": "max_tokens", "scope": "tenant"})
    assert get_answer["result"]["action"] == "get"

    all_answer = config_handler.handle({"block": "chat", "key": "", "value": "", "scope": "platform"})
    assert all_answer["result"]["action"] == "get_all"
    assert isinstance(all_answer["result"]["config"], dict)
