"""Domain-pack acceptance for the executive-programs tracks.

The COO and CEO packs are DATA, so these tests are the only thing standing
between a plausible-looking YAML edit and a program a client pays for. Every
input is derived from the pack files themselves (and from the shipped JSON
Schema), never from a copy of their content kept here: a helper that
hard-codes "16" or a theme string would pass while the pack it describes went
stale.

No network, no server, no store: load_track reads a file and returns a model.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from app.cerebrum_product_kernel.programs import Track, TrackError, load_track

REPO_ROOT = Path(__file__).resolve().parents[1]
PACK_DIR = REPO_ROOT / "app" / "factory" / "standards" / "domain_packs" / "executive_programs"
SCHEMA_PATH = REPO_ROOT / "app" / "cerebrum_product_kernel" / "programs" / "track.v1.schema.json"

# The two packs the product promises. Kept as filenames, not content: the tests
# below read whatever is inside them.
EXPECTED_PACKS = ("ceo.v1.yaml", "coo.v1.yaml")
# Parametrised over the promised packs rather than over every *.yaml in the
# directory: a neighbouring pack is somebody else's acceptance problem, and a
# suite that fails because the directory grew is a flaky gate, not a finding.
PACK_NAMES = list(EXPECTED_PACKS)


def _pack_path(name: str) -> Path:
    path = PACK_DIR / name
    assert path.is_file(), f"domain pack missing: {path}"
    return path


def _track(name: str) -> Track:
    track = load_track(_pack_path(name))
    assert isinstance(track, Track)
    return track


def _weeks(track: Track) -> list[Any]:
    return [week for term in track.terms for week in term.weeks]


def _pack_data(name: str) -> dict[str, Any]:
    data = yaml.safe_load(_pack_path(name).read_text(encoding="utf-8"))
    assert isinstance(data, dict), f"{name} did not parse to a mapping"
    return data


def _mutated_copy(name: str, mutate, tmp_path: Path) -> Path:
    """Write `mutate(pack_data)` back out as YAML, for a refusal test.

    The starting document is the shipped pack, so the only defective thing in
    the file is the one thing the caller changed.
    """
    data = _pack_data(name)
    mutate(data)
    target = tmp_path / name
    target.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return target


def _schema() -> dict[str, Any]:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


# --- a small JSON Schema (2020-12) checker -------------------------------
# Only the keywords the shipped schema uses, but they are applied for real:
# additionalProperties false, required, const, pattern, minimum, minItems and
# maxItems. A structural conformance check beats asserting "the file parses":
# an extra field or a sixth criterion must fail here.

_JSON_TYPES = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "null": lambda v: v is None,
}


def _resolve(node: dict[str, Any], root: dict[str, Any]) -> dict[str, Any]:
    while "$ref" in node:
        ref = node["$ref"]
        assert ref.startswith("#/"), f"unsupported external ref {ref!r}"
        node = root
        for part in ref[2:].split("/"):
            node = node[part]
    return node


def _validate(value: Any, node: dict[str, Any], root: dict[str, Any], path: str) -> None:
    node = _resolve(node, root)

    if "type" in node:
        declared = node["type"]
        allowed = declared if isinstance(declared, list) else [declared]
        assert any(_JSON_TYPES[t](value) for t in allowed), (
            f"{path}: {value!r} is not of type {allowed}"
        )
    if "const" in node:
        assert value == node["const"], f"{path}: expected const {node['const']!r}, got {value!r}"
    if "anyOf" in node:
        branches = node["anyOf"]
        failures = []
        for branch in branches:
            try:
                _validate(value, branch, root, path)
            except AssertionError as exc:
                failures.append(str(exc))
            else:
                break
        else:
            assert False, f"{path}: {value!r} matched no anyOf branch ({failures})"

    if isinstance(value, str) and "pattern" in node:
        assert re.fullmatch(node["pattern"], value), (
            f"{path}: {value!r} does not match {node['pattern']!r}"
        )
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in node:
            assert value >= node["minimum"], f"{path}: {value} below minimum {node['minimum']}"

    if isinstance(value, dict):
        properties = node.get("properties", {})
        for required in node.get("required", []):
            assert required in value, f"{path}: required property {required!r} is missing"
        if node.get("additionalProperties", True) is False:
            unexpected = sorted(set(value) - set(properties))
            assert not unexpected, f"{path}: properties not allowed by the schema: {unexpected}"
        for key, sub_node in properties.items():
            if key in value:
                _validate(value[key], sub_node, root, f"{path}.{key}")

    if isinstance(value, list):
        if "minItems" in node:
            assert len(value) >= node["minItems"], f"{path}: {len(value)} items, minItems {node['minItems']}"
        if "maxItems" in node:
            assert len(value) <= node["maxItems"], f"{path}: {len(value)} items, maxItems {node['maxItems']}"
        if "items" in node:
            for index, item in enumerate(value):
                _validate(item, node["items"], root, f"{path}[{index}]")


# --- the packs ------------------------------------------------------------

def test_both_domain_packs_are_present():
    found = {path.name for path in PACK_DIR.glob("*.yaml")}

    for name in EXPECTED_PACKS:
        assert (PACK_DIR / name).is_file(), f"domain pack missing: {PACK_DIR / name}"
    assert set(EXPECTED_PACKS) <= found, f"{PACK_DIR} holds {sorted(found)}"


@pytest.mark.parametrize("pack_name", PACK_NAMES)
def test_pack_loads_and_its_weeks_match_length_weeks(pack_name):
    track = _track(pack_name)

    assert track.schema_version == "track.v1"
    assert track.name.strip(), f"{pack_name}: empty name"
    assert track.audience.strip(), f"{pack_name}: empty audience"
    assert len(track.terms) == 4, f"{pack_name}: expected four terms, got {len(track.terms)}"
    assert [term.number for term in track.terms] == [1, 2, 3, 4]
    assert [len(term.weeks) for term in track.terms] == [4, 4, 4, 4]

    listed = sum(len(term.weeks) for term in track.terms)
    assert listed == 16, f"{pack_name}: {listed} weeks listed, expected 16"
    assert track.length_weeks == 16
    assert listed == track.length_weeks


@pytest.mark.parametrize("pack_name", PACK_NAMES)
def test_hours_per_week_is_nine(pack_name):
    assert _track(pack_name).hours_per_week == 9


@pytest.mark.parametrize("pack_name", PACK_NAMES)
def test_rubric_weights_are_memo_heavy(pack_name):
    weights = _track(pack_name).weights

    assert (weights.memos, weights.defenses, weights.capstone) == (60, 20, 20)
    assert weights.memos + weights.defenses + weights.capstone == 100


@pytest.mark.parametrize("pack_name", PACK_NAMES)
def test_band_thresholds_are_ninety_eighty_seventy(pack_name):
    rubric = _track(pack_name).rubric

    assert rubric.points_each == 20
    assert rubric.bands["A"] == 90
    assert rubric.bands["B"] == 80
    assert rubric.bands["C"] == 70
    assert rubric.bands["rewrite_below"] == 70


@pytest.mark.parametrize("pack_name", PACK_NAMES)
def test_rubric_has_exactly_five_scored_criteria(pack_name):
    rubric = _track(pack_name).rubric
    criteria = rubric.criteria

    assert len(criteria) == 5
    assert all(criterion.name.strip() for criterion in criteria), "unnamed criterion"
    assert len({criterion.name for criterion in criteria}) == 5, "duplicate criterion names"
    assert {criterion.full_marks for criterion in criteria} == {"20 points"}
    assert len(criteria) * rubric.points_each == 100


@pytest.mark.parametrize("pack_name", PACK_NAMES)
def test_every_week_has_theme_question_and_deliverable(pack_name):
    for week in _weeks(_track(pack_name)):
        assert week.theme.strip(), f"week {week.number}: empty theme"
        assert week.case.decision_question.strip(), f"week {week.number}: empty decision question"
        assert week.deliverable.title.strip(), f"week {week.number}: deliverable without a title"
        assert week.deliverable.brief.strip(), f"week {week.number}: deliverable without a brief"
        assert week.deliverable.pages >= 1, f"week {week.number}: deliverable pages < 1"


@pytest.mark.parametrize("pack_name", PACK_NAMES)
def test_every_week_assigns_a_reading_and_a_case(pack_name):
    for week in _weeks(_track(pack_name)):
        assert len(week.readings) >= 1, f"week {week.number}: no readings"
        for reading in week.readings:
            assert reading.title.strip(), f"week {week.number}: reading without a title"
            assert reading.author.strip(), f"week {week.number}: reading without an author"
        assert week.case.title.strip(), f"week {week.number}: case without a title"


@pytest.mark.parametrize("pack_name", PACK_NAMES)
def test_week_numbers_are_one_to_sixteen_without_gaps(pack_name):
    track = _track(pack_name)
    numbers = [week.number for week in _weeks(track)]

    assert sorted(numbers) == list(range(1, 17))
    assert len(numbers) == len(set(numbers)), f"{pack_name}: duplicate week numbers {numbers}"
    assert [week.number for week in track.terms[0].weeks] == list(range(1, 5))
    assert [week.number for week in track.terms[1].weeks] == list(range(5, 9))
    assert [week.number for week in track.terms[2].weeks] == list(range(9, 13))
    assert [week.number for week in track.terms[3].weeks] == list(range(13, 17))


@pytest.mark.parametrize("pack_name", PACK_NAMES)
def test_track_id_is_a_slug(pack_name):
    track = _track(pack_name)

    assert re.fullmatch(r"^[a-z0-9-]+$", track.id), f"{pack_name}: id {track.id!r} is not a slug"


def test_track_ids_are_distinct_across_packs():
    ids = [_track(name).id for name in PACK_NAMES]

    assert len(ids) == len(set(ids)), f"two packs share an id: {ids}"


def test_themes_are_distinct_within_each_pack():
    for pack_name in PACK_NAMES:
        themes = [week.theme for week in _weeks(_track(pack_name))]
        assert len(set(themes)) == 16, f"{pack_name}: repeated theme across weeks"


# --- the engine refuses a defective document -----------------------------

@pytest.mark.parametrize("pack_name", PACK_NAMES)
def test_missing_rubric_is_refused_by_field_path(pack_name, tmp_path):
    path = _mutated_copy(pack_name, lambda data: data.pop("rubric"), tmp_path)

    with pytest.raises(TrackError) as excinfo:
        load_track(path)

    message = str(excinfo.value)
    assert "rubric" in message
    assert message.startswith("rubric"), f"message does not lead with the field path: {message}"


@pytest.mark.parametrize("pack_name", PACK_NAMES)
def test_weights_that_do_not_sum_to_one_hundred_are_refused(pack_name, tmp_path):
    def mutate(data: dict[str, Any]) -> None:
        weights = data["weights"]
        # 60 / 20 / 30: two fields untouched, so only the sum is wrong.
        weights["capstone"] = 30
        assert weights["memos"] == 60 and weights["defenses"] == 20

    path = _mutated_copy(pack_name, mutate, tmp_path)

    with pytest.raises(TrackError) as excinfo:
        load_track(path)

    message = str(excinfo.value)
    assert "sum to 100" in message, message


@pytest.mark.parametrize("pack_name", PACK_NAMES)
def test_week_count_that_disagrees_with_length_weeks_is_refused(pack_name, tmp_path):
    def mutate(data: dict[str, Any]) -> None:
        data["terms"][-1]["weeks"].pop()  # 15 weeks; length_weeks deliberately untouched
        assert sum(len(term["weeks"]) for term in data["terms"]) == 15

    path = _mutated_copy(pack_name, mutate, tmp_path)

    with pytest.raises(TrackError) as excinfo:
        load_track(path)

    message = str(excinfo.value)
    assert "16" in message, message


# --- the shipped JSON Schema --------------------------------------------

def _object_nodes(node: Any, path: str = "$"):
    """Every object schema in the document, with its path."""
    if isinstance(node, dict):
        if isinstance(node.get("properties"), dict):
            yield path, node
        for key, child in node.items():
            yield from _object_nodes(child, f"{path}.{key}")
    elif isinstance(node, list):
        for index, child in enumerate(node):
            yield from _object_nodes(child, f"{path}[{index}]")


def test_json_schema_closes_every_object():
    schema = _schema()
    object_nodes = list(_object_nodes(schema))

    assert len(object_nodes) >= 8, f"schema declares only {len(object_nodes)} object shapes"
    for path, node in object_nodes:
        assert node.get("additionalProperties", True) is False, (
            f"{path} does not set additionalProperties false"
        )


def test_json_schema_declares_the_track_invariants():
    schema = _schema()
    root_properties = schema["properties"]
    defs = schema["$defs"]

    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == set(root_properties)
    assert root_properties["schema_version"]["const"] == "track.v1"
    assert root_properties["id"]["pattern"] == "^[a-z0-9-]+$"
    assert root_properties["length_weeks"]["minimum"] == 4
    assert root_properties["hours_per_week"]["type"] == "number"

    criteria = defs["Rubric"]["properties"]["criteria"]
    assert criteria["minItems"] == 5
    assert criteria["maxItems"] == 5

    weights = defs["Weights"]
    assert sorted(weights["required"]) == ["capstone", "defenses", "memos"]
    for name in ("memos", "defenses", "capstone"):
        assert weights["properties"][name]["type"] == "integer"

    assert defs["Deliverable"]["properties"]["pages"]["minimum"] == 1


@pytest.mark.parametrize("pack_name", PACK_NAMES)
def test_packs_conform_to_the_shipped_json_schema(pack_name):
    schema = _schema()

    _validate(_pack_data(pack_name), schema, schema, pack_name)


def test_json_schema_rejects_an_unknown_field():
    """additionalProperties false has to bite, or it is decoration."""
    schema = _schema()
    data = _pack_data(PACK_NAMES[0])
    data["rubric"]["hidden_bonus"] = 5

    with pytest.raises(AssertionError) as excinfo:
        _validate(data, schema, schema, "pack")

    assert "hidden_bonus" in str(excinfo.value)


def test_json_schema_rejects_a_sixth_criterion():
    schema = _schema()
    data = _pack_data(PACK_NAMES[0])
    extra = dict(data["rubric"]["criteria"][0])
    data["rubric"]["criteria"].append(extra)

    with pytest.raises(AssertionError) as excinfo:
        _validate(data, schema, schema, "pack")

    assert "maxItems" in str(excinfo.value)
