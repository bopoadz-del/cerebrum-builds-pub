"""Layered, scoped configuration: the resolver and the config capability.

These tests build their own records -- nothing here depends on another test
file or on the store.  They pin the two properties the capability is for:
the narrowest scope wins, and a read *at* a scope never sees a layer that
belongs to a different one.
"""

from __future__ import annotations

import pytest

from app import config_scope
from app.actions import config as config_handler


def record(block, key, value, scope, record_id=None):
    row = {"block": block, "key": key, "value": value, "scope": scope}
    if record_id is not None:
        row["id"] = record_id
    return row


# --------------------------------------------------------------------------
# scope precedence
# --------------------------------------------------------------------------


def test_scope_precedence_is_broadest_first():
    assert config_scope.SCOPE_PRECEDENCE == ("platform", "tenant", "block")
    assert config_scope.rank("platform") < config_scope.rank("tenant")
    assert config_scope.rank("tenant") < config_scope.rank("block")


def test_unknown_scope_ranks_negative_and_known_scope_refuses():
    for bogus in ("", "global", None, "BLOCKCHAIN", 7):
        assert config_scope.rank(bogus) == -1
    assert config_scope.rank(" Block ") == config_scope.rank("block")
    assert config_scope.known_scope("Tenant") == "tenant"
    with pytest.raises(config_scope.ScopeError):
        config_scope.known_scope("global")


def test_resolve_refuses_an_unknown_requested_scope():
    with pytest.raises(config_scope.ScopeError):
        config_scope.resolve([], "chat", "max_tokens", "global")


# --------------------------------------------------------------------------
# value normalisation
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("1024", 1024),
        ("384", 384),
        ("2.5", 2.5),
        ("true", True),
        ("false", False),
        ("null", None),
        ('{"retries": 3}', {"retries": 3}),
        ("[1, 2, 3]", [1, 2, 3]),
        ("kimi-k2-0905-preview", "kimi-k2-0905-preview"),
        ("chroma", "chroma"),
        ("", ""),
        (None, None),
        (1024, 1024),
    ],
)
def test_normalise_value_parses_json_and_keeps_plain_strings(raw, expected):
    assert config_scope.normalise_value(raw) == expected


def test_normalise_value_rejects_non_json_constants():
    assert config_scope.normalise_value("NaN") == "NaN"
    assert config_scope.normalise_value("Infinity") == "Infinity"


# --------------------------------------------------------------------------
# resolve: precedence and visibility
# --------------------------------------------------------------------------


def test_block_scope_beats_tenant_beats_platform():
    rows = [
        record("chat", "max_tokens", "512", "platform", 1),
        record("chat", "max_tokens", "2048", "tenant", 2),
        record("chat", "max_tokens", "4096", "block", 3),
    ]
    scoped = config_scope.resolve(rows, "chat", "max_tokens", "block")
    assert scoped["requested_scope"] == "block"
    assert scoped["found"] is True
    assert scoped["effective_scope"] == "block"
    assert scoped["effective_value"] == 4096
    assert [layer["scope"] for layer in scoped["layers"]] == ["platform", "tenant", "block"]
    assert [layer["record_id"] for layer in scoped["layers"]] == [1, 2, 3]
    assert scoped["overridden"] == ["platform", "tenant"]

    tenant = config_scope.resolve(rows, "chat", "max_tokens", "tenant")
    assert tenant["effective_scope"] == "tenant"
    assert tenant["effective_value"] == 2048
    assert tenant["overridden"] == ["platform"]
    assert [layer["scope"] for layer in tenant["layers"]] == ["platform", "tenant"]

    platform = config_scope.resolve(rows, "chat", "max_tokens", "platform")
    assert platform["effective_scope"] == "platform"
    assert platform["effective_value"] == 512
    assert platform["overridden"] == []


def test_a_narrower_scope_never_wins_for_a_broader_request():
    rows = [
        record("chat", "max_tokens", "2048", "tenant", 2),
        record("chat", "max_tokens", "4096", "block", 3),
    ]
    platform = config_scope.resolve(rows, "chat", "max_tokens", "platform")
    assert platform["found"] is False
    assert platform["effective_value"] is None
    assert platform["effective_scope"] is None
    assert platform["layers"] == []

    tenant = config_scope.resolve(rows, "chat", "max_tokens", "tenant")
    assert tenant["effective_value"] == 2048
    assert "block" not in [layer["scope"] for layer in tenant["layers"]]


def test_only_the_named_block_and_key_participate():
    rows = [
        record("chat", "max_tokens", "2048", "block"),
        record("chat", "default_provider", "kimi", "block"),
        record("vector", "max_tokens", "9", "block"),
    ]
    scoped = config_scope.resolve(rows, "chat", "max_tokens", "block")
    assert scoped["effective_value"] == 2048
    assert len(scoped["layers"]) == 1
    assert scoped["block"] == "chat" and scoped["key"] == "max_tokens"


def test_values_are_normalised_in_layers_and_effective_value():
    rows = [
        record("chat", "streaming", "true", "platform"),
        record("chat", "streaming", "false", "tenant"),
        record("chat", "providers", '{"retries": 3}', "block"),
    ]
    streaming = config_scope.resolve(rows, "chat", "streaming", "block")
    assert [layer["value"] for layer in streaming["layers"]] == [True, False]
    assert streaming["effective_value"] is False
    providers = config_scope.resolve(rows, "chat", "providers", "block")
    assert providers["effective_value"] == {"retries": 3}


def test_last_record_for_a_scope_wins():
    rows = [
        record("chat", "max_tokens", "1024", "tenant", 1),
        record("chat", "max_tokens", "2048", "tenant", 2),
    ]
    scoped = config_scope.resolve(rows, "chat", "max_tokens", "tenant")
    assert scoped["effective_value"] == 2048
    assert scoped["layers"] == [{"scope": "tenant", "value": 2048, "record_id": 2}]


def test_records_with_an_unknown_scope_are_ignored():
    rows = [
        record("chat", "max_tokens", "4096", "galaxy"),
        record("chat", "max_tokens", "2048", "tenant"),
    ]
    scoped = config_scope.resolve(rows, "chat", "max_tokens", "block")
    assert [layer["scope"] for layer in scoped["layers"]] == ["tenant"]
    assert scoped["effective_value"] == 2048


# --------------------------------------------------------------------------
# summarise
# --------------------------------------------------------------------------


def test_summarise_resolves_every_block_and_key_at_block_scope():
    rows = [
        record("chat", "max_tokens", "512", "platform"),
        record("chat", "max_tokens", "2048", "tenant"),
        record("chat", "streaming", "true", "tenant"),
        record("vector", "backend", "chroma", "platform"),
        record("vector", "backend", "memory", "block"),
        record("empty", "", "ignored", "block"),
    ]
    summary = config_scope.summarise(rows)
    assert [(item["block"], item["key"]) for item in summary] == [
        ("chat", "max_tokens"),
        ("chat", "streaming"),
        ("vector", "backend"),
    ]
    by_key = {(item["block"], item["key"]): item for item in summary}
    assert by_key[("chat", "max_tokens")]["effective_value"] == 2048
    assert by_key[("chat", "max_tokens")]["effective_scope"] == "tenant"
    assert by_key[("chat", "max_tokens")]["requested_scope"] == "block"
    assert by_key[("chat", "streaming")]["effective_value"] is True
    assert by_key[("vector", "backend")]["effective_value"] == "memory"
    assert by_key[("vector", "backend")]["overridden"] == ["platform"]


def test_summarise_of_nothing_is_empty():
    assert config_scope.summarise([]) == []
    assert config_scope.summarise(None) == []


# --------------------------------------------------------------------------
# the capability handler
# --------------------------------------------------------------------------


def test_handler_keeps_its_module_contract():
    assert config_handler.AUTHORED_BY == "codewhale exec"
    assert config_handler.CAPABILITY_ID == "config"
    assert config_handler.ENTITY == "config"
    assert config_handler.BLOCK_IDS == ["config"]
    assert config_handler.BLOCK_DEFAULT_ACTIONS == {"config": "get"}


def test_handler_action_follows_the_record():
    written = config_handler.handle(
        {"block": "chat", "key": "max_tokens", "value": "2048", "scope": "tenant"}
    )
    assert written["ok"] is True
    assert written["result"]["action"] == "set"
    assert written["record"] == {
        "block": "chat",
        "key": "max_tokens",
        "value": "2048",
        "scope": "tenant",
    }
    read = config_handler.handle({"block": "chat", "key": "max_tokens", "scope": "tenant"})
    assert read["result"]["action"] == "get"
    listed = config_handler.handle({"block": "chat", "key": "", "value": "", "scope": "platform"})
    assert listed["result"]["action"] == "get_all"


def test_handler_get_resolves_the_supplied_records():
    rows = [
        record("chat", "max_tokens", "1024", "platform", 1),
        record("chat", "max_tokens", "2048", "tenant", 2),
    ]
    tenant = config_handler.handle(
        {"block": "chat", "key": "max_tokens", "scope": "tenant", "records": rows}
    )
    scoped = tenant["result"]["scoped"]
    assert scoped["requested_scope"] == "tenant"
    assert scoped["effective_scope"] == "tenant"
    assert scoped["effective_value"] == 2048
    assert scoped["overridden"] == ["platform"]
    assert [layer["scope"] for layer in scoped["layers"]] == ["platform", "tenant"]
    assert tenant["result"]["effective_value"] == 2048
    assert tenant["result"]["effective_scope"] == "tenant"

    platform = config_handler.handle(
        {"block": "chat", "key": "max_tokens", "scope": "platform", "records": rows}
    )
    assert platform["result"]["scoped"]["effective_value"] == 1024
    assert platform["result"]["scoped"]["effective_scope"] == "platform"
    assert tenant["result"]["digest"] != platform["result"]["digest"]


def test_handler_get_without_records_falls_back_to_the_block_default():
    answer = config_handler.handle({"block": "chat", "key": "max_tokens", "scope": "tenant"})
    scoped = answer["result"]["scoped"]
    assert scoped["requested_scope"] == "tenant"
    assert scoped["found"] is True
    assert scoped["effective_scope"] == config_scope.DEFAULT_LAYER
    assert isinstance(scoped["effective_value"], int)
    assert [layer["scope"] for layer in scoped["layers"]] == [config_scope.DEFAULT_LAYER]
    assert scoped["layers"][0]["record_id"] is None


def test_handler_get_of_an_unknown_key_or_block_is_not_found():
    unknown_key = config_handler.handle({"block": "chat", "key": "no_such_key", "scope": "block"})
    assert unknown_key["result"]["scoped"]["found"] is False
    unknown_block = config_handler.handle({"block": "nope", "key": "max_tokens", "scope": "block"})
    assert unknown_block["result"]["scoped"]["found"] is False


def test_handler_get_all_summarises_defaults_and_stored_records():
    plain = config_handler.handle({"block": "chat", "scope": "platform"})
    assert plain["result"]["action"] == "get_all"
    assert plain["result"]["summary"], "the block's own defaults must be summarised"
    assert plain["result"]["summary_size"] == len(plain["result"]["summary"])

    rows = [record("vector", "dimension", "768", "tenant", 7)]
    overlaid = config_handler.handle({"block": "chat", "scope": "tenant", "records": rows})
    for item in overlaid["result"]["summary"]:
        assert item["effective_value"] is not None
    vector = [
        item
        for item in overlaid["result"]["summary"]
        if item["block"] == "vector" and item["key"] == "dimension"
    ]
    assert vector and vector[0]["effective_value"] == 768
    assert vector[0]["effective_scope"] == "tenant"
    assert overlaid["result"]["summary_size"] == len(overlaid["result"]["summary"])


def test_handler_answers_move_with_scope_and_value():
    as_platform = config_handler.handle(
        {"block": "chat", "key": "max_tokens", "value": "1024", "scope": "platform"}
    )
    as_block = config_handler.handle(
        {"block": "chat", "key": "max_tokens", "value": "1024", "scope": "block"}
    )
    other_value = config_handler.handle(
        {"block": "chat", "key": "max_tokens", "value": "4096", "scope": "platform"}
    )
    assert as_platform["result"] != as_block["result"]
    assert as_platform["result"] != other_value["result"]
    assert as_platform["result"]["scope_rank"] < as_block["result"]["scope_rank"]
    assert as_block["result"]["scope_precedence"] == list(config_scope.SCOPE_PRECEDENCE)


def test_handler_stores_values_as_strings_and_keeps_parsed_values_in_the_result():
    answer = config_handler.handle(
        {"block": "chat", "key": "providers", "value": {"retries": 3}, "scope": "block"}
    )
    assert answer["ok"] is True
    assert answer["id"] is None
    assert answer["record"]["value"] == '{"retries": 3}'
    assert isinstance(answer["record"]["value"], str)


def test_handler_fails_closed_when_the_block_fails(monkeypatch):
    monkeypatch.setattr(
        config_handler, "execute", lambda *a, **k: {"status": "error", "error": "block exploded"}
    )
    answer = config_handler.handle({"block": "chat", "key": "max_tokens", "scope": "block"})
    assert answer["ok"] is False
    assert answer["error_kind"] == "block_failed"
    assert "block exploded" in answer["error"]


# --------------------------------------------------------------------------
# route read view
# --------------------------------------------------------------------------


def test_list_view_resolves_the_effective_value_per_block_and_key():
    from app.actions.config import list_view

    records = [
        {"id": 1, "block": "chat", "key": "max_tokens", "value": "512", "scope": "platform"},
        {"id": 2, "block": "chat", "key": "max_tokens", "value": "2048", "scope": "tenant"},
        {"id": 3, "block": "chat", "key": "max_tokens", "value": "4096", "scope": "block"},
        {"id": 4, "block": "vector", "key": "dimension", "value": "384", "scope": "tenant"},
    ]
    view = list_view(records, {"scope": "tenant"})
    assert view["filtered_by"] == {"scope": "tenant"}
    assert view["scope_precedence"] == ["platform", "tenant", "block"]
    by_pair = {(row["block"], row["key"]): row for row in view["effective"]}
    assert by_pair[("chat", "max_tokens")]["effective_value"] == 4096
    assert by_pair[("chat", "max_tokens")]["effective_scope"] == "block"
    assert by_pair[("vector", "dimension")]["effective_value"] == 384


def test_list_view_of_no_records_is_empty():
    from app.actions.config import list_view

    view = list_view([], None)
    assert view["effective"] == []
    assert view["filtered_by"] == {}
