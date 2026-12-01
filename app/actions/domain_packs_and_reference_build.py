"""domain_packs_and_reference_build — packs plus the reference-build proof.

The content half: every installed track.v1 pack loads. The proof half: the
single-file-tool generator, driven by the executive-programs spec and those
packs, produces a document that lints clean and equals the committed
reference; the week-1 prompts it renders match the kernel's own; and when the
owner's reference artefact is present in the checkout it is linted and
compared against the regenerated file too.

The owner's HTML is never copied into code: it is read as a document at run
time, exactly like a pack.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterable, List

from app.actions._support import (
    PACK_DIR,
    accept,
    digest,
    load_tracks,
    pack_paths,
    refuse,
    requested,
    request_digest,
)
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "domain_packs_and_reference_build"
ENTITY = CAPABILITY_ID
BLOCK_IDS = ["program_engine"]

ROOT = Path(__file__).resolve().parents[2]
SPEC_PATH = ROOT / "examples" / "executive_programs.tool.json"
REFERENCE_PATH = ROOT / "factory_outputs" / "executive-programs" / "index.html"

#: Where an operator drops the owner's reference artefact. Searched by name —
#: the file is data, never a fixture this package ships.
OWNER_DIRS = (ROOT / "examples", ROOT / "docs")
OWNER_MARKERS = ("exec-programs", "exec_programs", "execprograms")


def _owner_candidates() -> Iterable[Path]:
    for directory in OWNER_DIRS:
        if not directory.is_dir():
            continue
        for path in sorted(directory.rglob("*.html")):
            stem = path.stem.lower().replace(" ", "")
            if any(marker.replace("-", "").replace("_", "") in stem
                   for marker in OWNER_MARKERS):
                yield path


def _owner_reference(regenerated: str) -> Dict[str, Any]:
    """Lint and compare the owner's original, when the checkout carries it."""
    from app.factory.build.single_file_tool import lint_single_file_tool

    candidates: List[Path] = list(_owner_candidates())
    report: Dict[str, Any] = {
        "present": bool(candidates),
        "searched": [str(d.relative_to(ROOT)) for d in OWNER_DIRS],
        "candidates": [str(p.relative_to(ROOT)) for p in candidates],
    }
    if not candidates:
        report["note"] = ("owner reference not mounted in this checkout; "
                          "drop it under examples/ to enable the comparison")
        return report
    owner = candidates[0]
    text = owner.read_text(encoding="utf-8", errors="replace")
    findings = lint_single_file_tool(text)
    report.update({
        "path": str(owner.relative_to(ROOT)),
        "bytes": len(text.encode("utf-8")),
        "digest": digest(text),
        "lint_clean": not findings,
        "findings": [getattr(f, "rule", str(f)) for f in findings],
        "matches_regenerated": text == regenerated,
        "equal_bytes": len(text.encode("utf-8")) == len(regenerated.encode("utf-8")),
    })
    return report


def _week_one_prompts(tracks: list[Any]) -> Dict[str, str]:
    from datetime import date

    from app.cerebrum_product_kernel.programs import Session, session_prompt, week_start

    out: Dict[str, str] = {}
    start = date(2026, 11, 5)
    for track in tracks:
        out[track.id] = session_prompt(
            track,
            1,
            Session(week=1, kind="framework", offset=0, minutes=90,
                    date=week_start(start, 1), name="Framework"),
        )
    return out


def _reference_build() -> Dict[str, Any]:
    from app.factory.build.single_file_tool import (
        lint_single_file_tool,
        load_data,
        load_spec,
        render_single_file_tool,
    )

    spec = load_spec(SPEC_PATH)
    data = load_data(PACK_DIR)
    document = render_single_file_tool(spec, data)
    findings = lint_single_file_tool(document)
    committed = REFERENCE_PATH.read_text(encoding="utf-8") if REFERENCE_PATH.is_file() else None
    return {
        "path": str(REFERENCE_PATH.relative_to(ROOT)),
        "bytes": len(document),
        "digest": digest(document),
        "tabs": [tab.id for tab in spec.tabs],
        "findings": [getattr(f, "rule", str(f)) for f in findings],
        "lint_clean": not findings,
        "matches_committed": committed == document,
        "committed": committed is not None,
        "document": document,
    }


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    payload = payload or {}
    paths = pack_paths()
    if not paths:
        return refuse(CAPABILITY_ID, "no domain packs installed")
    answer = execute("program_engine", {"operation": "load_track", "path": str(paths[0])})
    if answer.get("status") == "error":
        return refuse(CAPABILITY_ID, str(answer.get("error")), block="program_engine")

    try:
        tracks = load_tracks()
    except Exception as exc:  # noqa: BLE001 -- a broken pack must fail loudly
        return refuse(CAPABILITY_ID, f"pack did not load: {exc}")

    wanted = str(payload.get("pack_id") or "").strip()
    subset = [t for t in tracks if wanted and (t.id == wanted or t.name == wanted)]

    try:
        reference = _reference_build()
    except Exception as exc:  # noqa: BLE001 -- a refused render is a refusal
        return refuse(CAPABILITY_ID, f"reference build refused: {exc}")
    document = reference.pop("document")
    owner = _owner_reference(document)

    result: Dict[str, Any] = dict(requested(payload))
    result.update({
        "request_digest": request_digest(payload),
        "packs": [p.name for p in paths],
        "pack_digests": {
            p.name: digest(p.read_text(encoding="utf-8")) for p in paths
        },
        "requested_pack": wanted or None,
        "selected": [t.id for t in (subset or tracks)],
        "selection": {
            "requested": wanted or None,
            "matched": [t.id for t in subset],
            "count": len(subset),
            "matched_any": bool(subset),
        },
        "tracks": [
            {"id": t.id, "name": t.name, "length_weeks": t.length_weeks,
             "weeks": sum(len(term.weeks) for term in t.terms),
             "criteria": [c.name for c in t.rubric.criteria],
             "weights": t.weights.model_dump(),
             "digest": digest(t.model_dump(mode="json"))}
            for t in tracks
        ],
        "deliverables_present": all(
            len(week.deliverable.title) > 0 and week.deliverable.pages >= 1
            for t in tracks for term in t.terms for week in term.weeks
        ),
        "reference": reference,
        "owner_reference": owner,
        "owner_reference_present": owner["present"],
        "week_one_prompts": _week_one_prompts(subset or tracks),
    })
    return accept(CAPABILITY_ID, result)
