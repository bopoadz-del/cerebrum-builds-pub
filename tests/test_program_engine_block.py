"""The program_engine Store block's own contract.

The block is the kernel's Store surface: it re-exports the kernel API, is
dual-registered (Store registration + Factory shelf + kit manifest), and is
pinned in the blocks lock. These tests hold it to that contract and prove its
``run()`` answers with the kernel's own results, so the block and the package
cannot drift into two engines.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.cerebrum_product_kernel.programs import (
    State,
    backup,
    load_track,
    markdown,
)
from block_registry.program_engine.block import run

ROOT = Path(__file__).resolve().parents[1]
PACK_DIR = ROOT / "app" / "factory" / "standards" / "domain_packs" / "executive_programs"
PACKS = sorted(PACK_DIR.glob("*.yaml"))
REGISTRY_MANIFEST = ROOT / "block_registry" / "program_engine" / "block.json"
VENDORED_MANIFEST = ROOT / "vendor" / "blocks" / "program_engine" / "block.json"


def _manifest(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_registration_names_the_kernel_it_reexports() -> None:
    document = _manifest(REGISTRY_MANIFEST)
    assert document["id"] == "program_engine"
    assert document["version"] == "1.0.0"
    assert document["kit"] == "platform"
    assert document["trust_tier"] == "platform"
    assert "structured program" in document["description"].lower()
    from app import cerebrum_product_kernel

    kernel_api = cerebrum_product_kernel.programs
    assert document["exports"]
    missing = [name for name in document["exports"] if not hasattr(kernel_api, name)]
    assert missing == [], missing


def test_dual_registration_matches_the_store_manifest() -> None:
    shelf = json.loads(
        (ROOT / "app" / "factory" / "shelves" / "factory_blocks.json")
        .read_text(encoding="utf-8")
    )
    entry = next(row for row in shelf["blocks"] if row["id"] == "program_engine")
    assert entry["version"] == "1.0.0"
    assert entry["kit"] == "platform"
    assert entry["trust_tier"] == "platform"

    manifest = json.loads(
        (ROOT / "kits" / "platform" / "manifest.json").read_text(encoding="utf-8")
    )
    assert "program_engine" in manifest["blocks"]
    assert "program_engine" in manifest["product_blocks"]
    assert manifest["vendored_blocks"]["program_engine"] == "vendor/blocks/program_engine"

    lock = json.loads((ROOT / "blocks.lock.json").read_text(encoding="utf-8"))
    assert "program_engine" in json.dumps(lock)


def test_registry_and_vendored_manifests_agree() -> None:
    registry = _manifest(REGISTRY_MANIFEST)
    vendored = _manifest(VENDORED_MANIFEST)
    for key in ("id", "version", "trust_tier"):
        assert registry[key] == vendored[key], key
    if "kit" in vendored:
        assert registry["kit"] == vendored["kit"]


@pytest.mark.parametrize("pack", PACKS, ids=lambda p: p.stem)
def test_run_loads_a_pack_exactly_as_the_kernel_does(pack: Path) -> None:
    expected = load_track(pack)
    answer = run(input={"operation": "load_track", "path": str(pack)})
    assert answer["status"] == "success"
    loaded = answer["result"]
    assert loaded["id"] == expected.id
    assert loaded["name"] == expected.name
    assert loaded["length_weeks"] == expected.length_weeks
    assert [term["name"] for term in loaded["terms"]] == [
        term.name for term in expected.terms
    ]


def test_run_restores_the_kernel_backup_blob() -> None:
    track = load_track(PACKS[0])
    state = State(track=track.id, start="2026-11-05", data={})
    answer = run(input={"operation": "restore", "text": backup(state)})
    assert answer["status"] == "success"
    assert answer["result"]["track"] == track.id
    assert answer["result"]["start"] == "2026-11-05"


def test_run_markdown_matches_the_kernel_export() -> None:
    track = load_track(PACKS[0])
    state = State(track=track.id, start="2026-11-05", data={})
    answer = run(input={
        "operation": "markdown",
        "track": track.model_dump(mode="json"),
        "state": json.loads(backup(state)),
    })
    assert answer["status"] == "success"
    assert answer["result"] == markdown(track, state)


def test_unknown_operation_is_an_error_envelope_not_a_success() -> None:
    answer = run(input={"operation": "no-such-operation"})
    assert answer["status"] == "error"
    assert "unknown operation" in answer["result"]


def test_a_refused_document_is_an_error_envelope() -> None:
    answer = run(input={"operation": "load_track", "path": "/nonexistent/track.v1.yaml"})
    assert answer["status"] == "error"
