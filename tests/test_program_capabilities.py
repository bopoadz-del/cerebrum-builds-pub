"""Capability handlers exercise their declared fields, not a canned answer."""

from __future__ import annotations

import importlib
import json
from pathlib import Path

import pytest

from app.actions import (
    domain_packs_and_reference_build as packs,
    export_backup_restore as export,
    program_calendar as calendar,
    program_engine as engine,
    session_modes_and_prompts as prompts,
    track_schema_kernel as kernel,
)


def test_track_schema_kernel_resolves_a_named_track() -> None:
    result = kernel.handle({"title": "lookup", "track_id": "coo", "status": "draft"})
    assert result["ok"] is True
    assert result["result"]["id"] == "coo"
    assert result["result"]["matched"] is True
    assert result["result"]["length_weeks"] == 16


def test_track_schema_kernel_reports_an_unknown_track() -> None:
    result = kernel.handle({"title": "lookup", "track_id": "not-a-track"})
    assert result["ok"] is True
    assert result["result"]["matched"] is False
    assert result["result"]["requested_track"] == "not-a-track"
    assert set(result["result"]["available_tracks"]) == {"ceo", "coo"}


def test_track_schema_kernel_reports_an_invalid_inline_document() -> None:
    """An invalid document is answered with its dotted path, not a crash."""
    schema = json.loads(
        (Path(__file__).resolve().parents[1] / "app" / "cerebrum_product_kernel"
         / "programs" / "track.v1.schema.json").read_text(encoding="utf-8")
    )
    version_field = next(
        name for name, rule in (schema.get("properties") or {}).items()
        if isinstance(rule, dict) and "const" in rule
    )
    result = kernel.handle({"title": "inline",
                            "track_yaml": {version_field: "track.v1"}})
    assert result["ok"] is True
    assert result["result"]["matched"] is False
    document = result["result"]["document"]
    assert document["valid"] is False
    assert document["error_class"] == "TrackError"
    assert document["path"].startswith("track") or document["path"]


def test_calendar_derives_defenses_and_honours_the_caller_length() -> None:
    result = calendar.handle({"title": "schedule", "track_id": "ceo",
                              "start_date": "2026-11-05", "length_weeks": 8})
    body = result["result"]
    assert result["ok"] is True
    assert body["length_weeks"] == 8
    assert body["session_count"] == 48
    assert body["defenses"], "a term that closes inside the program has a defense"
    assert body["week_one"][0]["date"] == "2026-11-05"


def test_export_restores_a_real_backup_and_refuses_a_json_non_backup() -> None:
    first = export.handle({"title": "export", "track_id": "ceo"})
    assert first["ok"] is True
    backup_text = first["result"]["backup"]

    restored = export.handle({"title": "restore", "track_id": "ceo",
                              "backup_text": backup_text})
    assert restored["ok"] is True
    assert restored["result"]["restored"] is True
    assert restored["result"]["start"] == first["result"]["start"]

    refused = export.handle({"title": "restore", "track_id": "ceo",
                             "backup_text": '{"nothing": true}'})
    assert refused["ok"] is False
    assert "not a backup" in refused["error"]


def test_one_prompt_wording_across_the_kernel_and_both_routes() -> None:
    """The block entry point and the mode route answer the kernel's prompt.

    Two capabilities serving two revisions of the same prompt is the defect
    this test exists to catch: the Store block re-exports the kernel API, so
    the text an operator gets from either route must be the kernel's.
    """
    from datetime import date

    from app.cerebrum_product_kernel.programs import (
        load_track,
        session_prompt,
        sessions,
    )

    pack = (Path(__file__).resolve().parents[1] / "app" / "factory"
            / "standards" / "domain_packs" / "executive_programs" / "coo.v1.yaml")
    track = load_track(pack)
    session = next(s for s in sessions(date(2026, 11, 5), track.length_weeks)
                   if s.week == 1 and s.kind == "framework")
    expected = session_prompt(track, 1, session)

    from_modes = prompts.handle({"title": "prompt", "track_id": "coo",
                                 "week": 1, "session_kind": "framework"})
    from_block = engine.handle({"title": "prompt", "track_id": "coo",
                                "week": 1, "operation": "session_prompt"})

    assert from_modes["ok"] is True and from_block["ok"] is True
    assert from_modes["result"]["prompt"] == expected
    assert from_block["result"]["prompt"] == expected
    assert from_block["result"]["loaded_id"] == track.id
    reading = track.terms[0].weeks[0].readings[0]
    assert reading.author in expected


def test_session_prompts_carry_the_defense_and_jury_instructions() -> None:
    result = prompts.handle({"title": "prompt", "track_id": "coo",
                             "week": 16, "session_kind": "lab"})
    body = result["result"]
    assert result["ok"] is True
    assert "never draft it for me" in body["prompt"]
    assert body["defense_prompt"] and body["jury_prompt"]
    assert body["mode"] == "sparring"


def test_reference_build_renders_the_committed_file_and_lints_clean() -> None:
    result = packs.handle({"title": "reference"})
    reference = result["result"]["reference"]
    assert result["ok"] is True
    assert reference["tabs"] == ["tracks", "week"]
    assert reference["lint_clean"] is True
    assert reference["committed"] is True
    assert reference["matches_committed"] is True
    assert set(result["result"]["week_one_prompts"]) == {"ceo", "coo"}


# -- every capability answers as a function of its request --------------------
# Two requests that differ must not collapse into one answer once the echoed
# input values are discounted. This is the regression guard for the graded
# "two inputs gave one result" finding: a handler whose answer is a constant
# (or whose only variation is the caller's own words handed back) fails here.

_TWO_INPUTS = {
    "track_schema_kernel": {
        "status": "draft", "title": "sample", "track_id": "sample",
        "track_yaml": "sample"},
    "program_calendar": {
        "length_weeks": "sample", "start_date": "sample", "status": "draft",
        "title": "sample", "track_id": "sample"},
    "domain_packs_and_reference_build": {
        "output_path": "sample", "pack_id": "sample", "status": "draft",
        "title": "sample"},
    "export_backup_restore": {
        "backup_text": "sample", "enrolment_state": "sample",
        "operation": "export", "status": "draft", "title": "sample",
        "track_id": "sample"},
    "audit": {
        "message": "sample", "resource_type": "sample", "status": "draft",
        "title": "sample"},
    "auth": {
        "permission": "sample", "role": "sample", "status": "draft",
        "title": "sample", "token": "sample"},
    "pdf": {
        "file_path": "sample", "operation": "extract_text", "status": "draft",
        "title": "sample"},
    "skills": {
        "action": "sample", "deliverable": "sample", "status": "draft",
        "title": "sample"},
    "version": {
        "block_id": "sample", "status": "draft", "title": "sample",
        "version": "sample"},
    "web": {
        "operation": "fetch", "status": "draft", "title": "sample",
        "url": "sample"},
}


def _second_request(payload):
    return {
        key: ("active" if key == "status" else value + " 2")
        if isinstance(value, str) else value
        for key, value in payload.items()
    }


def _discount_echoes(node, echoed):
    if isinstance(node, dict):
        return {key: _discount_echoes(value, echoed) for key, value in node.items()}
    if isinstance(node, list):
        return [_discount_echoes(value, echoed) for value in node]
    if isinstance(node, str) and node in echoed:
        return "<echo>"
    return node


@pytest.mark.parametrize("capability", sorted(_TWO_INPUTS))
def test_capability_answers_as_a_function_of_its_request(capability):
    module = importlib.import_module("app.actions." + capability)
    first = _TWO_INPUTS[capability]
    second = _second_request(first)
    echoed = {value for payload in (first, second)
              for value in payload.values() if isinstance(value, str)}

    answer_one = json.loads(json.dumps(module.handle(dict(first)), default=str))
    answer_two = json.loads(json.dumps(module.handle(dict(second)), default=str))

    assert _discount_echoes(answer_one, echoed) != _discount_echoes(answer_two, echoed), (
        capability + " answered two different requests with one result"
    )
