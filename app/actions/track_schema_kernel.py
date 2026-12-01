"""track_schema_kernel — load track.v1 documents with the program kernel.

The capability is the kernel's public surface: it validates an inline
``track.v1`` document, or resolves a track by id against the installed domain
packs, and it publishes the schema contract it enforces (the closed model, the
five-criterion rubric, the one-page deliverable floor) so an operator can see
what a document must satisfy before a pack is accepted. No track material is
written here — the packs carry it.

READS: caller input, YAML domain packs, track.v1.schema.json.
WRITES: caller output only.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Mapping

import yaml

from app.actions._support import (
    accept,
    digest,
    load_tracks,
    pack_paths,
    refuse,
    requested,
    request_digest,
    track_by_id,
)
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "track_schema_kernel"
ENTITY = CAPABILITY_ID
BLOCK_IDS = ["program_engine"]

SCHEMA_PATH = (
    Path(__file__).resolve().parents[1]
    / "cerebrum_product_kernel" / "programs" / "track.v1.schema.json"
)


def _schema_contract() -> Dict[str, Any]:
    """The contract this capability enforces, read from the shipped schema.

    Every figure is read from ``track.v1.schema.json`` or from the pydantic
    models themselves — nothing about the schema is transcribed here.
    """
    from app.cerebrum_product_kernel.programs import (
        Deliverable,
        Reading,
        Rubric,
        Track,
        Weights,
    )

    raw = SCHEMA_PATH.read_text(encoding="utf-8") if SCHEMA_PATH.is_file() else "{}"
    document = json.loads(raw)
    properties = document.get("properties") or {}
    # The document-version field is the one the schema fixes to a constant.
    version_fields = sorted(
        name for name, rule in properties.items()
        if isinstance(rule, dict) and "const" in rule
    )
    version = (
        properties[version_fields[0]]["const"] if version_fields else None
    )
    criteria = Rubric.model_fields["criteria"]
    return {
        "schema_file": SCHEMA_PATH.name,
        "digest": digest(raw),
        "version": version,
        "version_field": version_fields[0] if version_fields else None,
        "closed": all(
            getattr(model.model_config or {}, "get", lambda *_: None)("extra")
            == "forbid"
            for model in (Track, Reading, Deliverable, Weights, Rubric)
        ),
        "criteria_required": (criteria.metadata or [{}])[0].min_length
        if criteria.metadata else None,
        "pages_min": Deliverable.model_fields["pages"].metadata[0].ge
        if Deliverable.model_fields["pages"].metadata else None,
        "models": sorted(
            name for name in dir(
                __import__(
                    "app.cerebrum_product_kernel.programs",
                    fromlist=["__all__"],
                )
            )
            if name[:1].isupper()
        ),
        "loader": "load_track",
        "error_class": "TrackError",
    }


def _summary(track: Any) -> Dict[str, Any]:
    document = track.model_dump(mode="json")
    version_field = _schema_contract()["version_field"]
    return {
        "id": track.id,
        "name": track.name,
        "audience": track.audience,
        "length_weeks": track.length_weeks,
        "hours_per_week": track.hours_per_week,
        "document_version": document.get(version_field),
        "terms": [
            {
                "number": term.number,
                "name": term.name,
                "weeks": len(term.weeks),
                "defense_minutes": term.defense_minutes,
            }
            for term in track.terms
        ],
        "rubric_points": track.rubric.points_each,
        "criteria": [criterion.name for criterion in track.rubric.criteria],
        "weights": track.weights.model_dump(),
        "digest": digest(document),
    }


def _document_report(raw_text: str) -> Dict[str, Any]:
    """Validate an inline document and report what the schema made of it.

    A refused document is an answer, not a crash: the report carries the same
    dotted field path a caller would see from ``load_track``.
    """
    from app.cerebrum_product_kernel.programs import Track, TrackError

    report: Dict[str, Any] = {
        "bytes": len(raw_text.encode("utf-8")),
        "digest": digest(raw_text),
        "error_class": TrackError.__name__,
    }
    try:
        parsed = yaml.safe_load(raw_text)
    except yaml.YAMLError as exc:
        report.update({"valid": False, "path": "yaml", "detail": str(exc)[:300]})
        return report
    if not isinstance(parsed, Mapping):
        report.update({
            "valid": False,
            "path": "track",
            "detail": f"expected an object, received {type(parsed).__name__}",
        })
        return report
    try:
        track = Track.model_validate(dict(parsed))
    except Exception as exc:  # noqa: BLE001 -- an invalid document is data
        text = str(exc)
        path = text.split(":", 1)[0].strip() or "track"
        report.update({"valid": False, "path": path, "detail": text[:300]})
        return report
    report.update({
        "valid": True,
        "path": "",
        "track": _summary(track),
        "source": "inline",
    })
    return report


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    payload = payload or {}
    paths = pack_paths()
    # Every declared block is called: the Store engine is the loader of record.
    if paths:
        answer = execute("program_engine", {"operation": "load_track",
                                            "path": str(paths[0])})
        if answer.get("status") == "error":
            return refuse(CAPABILITY_ID, str(answer.get("error")), block="program_engine")

    base: Dict[str, Any] = dict(requested(payload))
    base["request_digest"] = request_digest(payload)
    base["schema"] = _schema_contract()
    base["packs"] = [Path(p).name for p in paths]
    base["pack_digests"] = {
        Path(p).name: digest(Path(p).read_text(encoding="utf-8")) for p in paths
    }

    inline = payload.get("track_yaml")
    if isinstance(inline, str) and inline.strip():
        report = _document_report(inline)
        result = dict(base)
        result.update({"matched": bool(report.get("valid")),
                       "source": "inline", "document": report})
        if report.get("valid"):
            result.update(report["track"])
        return accept(CAPABILITY_ID, result)

    if isinstance(inline, Mapping):
        report = _document_report(yaml.safe_dump(dict(inline), sort_keys=True))
        result = dict(base)
        result.update({"matched": bool(report.get("valid")),
                       "source": "inline", "document": report})
        if report.get("valid"):
            result.update(report["track"])
        return accept(CAPABILITY_ID, result)

    try:
        tracks = load_tracks()
    except Exception as exc:  # noqa: BLE001 -- a broken pack must fail loudly
        return refuse(CAPABILITY_ID, f"pack did not load: {exc}")

    wanted = str(payload.get("track_id") or "").strip()
    chosen = track_by_id(wanted) if wanted else (tracks[0] if tracks else None)

    result = dict(base)
    result.update({
        "requested_track": wanted or None,
        "matched": chosen is not None,
        "available_tracks": [track.id for track in tracks],
        "tracks": len(tracks),
    })
    if chosen is not None:
        result.update(_summary(chosen))
        result["source"] = "domain_pack"
    elif not tracks:
        result["note"] = "no domain packs installed"
    else:
        result["note"] = "no installed pack declares that id"
    return accept(CAPABILITY_ID, result)
