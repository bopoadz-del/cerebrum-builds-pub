"""Shared domain helpers for the program capabilities.

Everything here reads the domain packs at run time: the kernel loads the
track.v1 YAML, and no track word (name, theme, reading, case, question,
deliverable, criterion) appears in this file or in any handler.
"""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path
from typing import Any

from app.cerebrum_product_kernel.programs import (
    SESSION_TEMPLATE,
    Session,
    State,
    Track,
    TrackError,
    backup,
    current_week,
    defense_prompt,
    jury_prompt,
    load_track,
    markdown,
    mode_for_kind,
    restore,
    session_prompt,
    sessions,
    week_start,
)

ROOT = Path(__file__).resolve().parents[1]
PACK_DIR = ROOT / "app" / "factory" / "standards" / "domain_packs" / "executive_programs"
SCHEMA_PATH = ROOT / "app" / "cerebrum_product_kernel" / "programs" / "track.v1.schema.json"
SESSIONS_PER_WEEK = len(SESSION_TEMPLATE)


def pack_paths() -> list[Path]:
    return sorted(p for p in PACK_DIR.glob("*.yaml") if p.is_file())


def load_packs() -> list[Track]:
    tracks: list[Track] = []
    for path in pack_paths():
        tracks.append(load_track(path))
    return tracks


def pack_for(track_id: str, tracks: list[Track] | None = None) -> Track:
    available = tracks if tracks is not None else load_packs()
    if not available:
        raise TrackError("no domain pack is installed")
    wanted = (track_id or "").strip()
    if not wanted:
        return available[0]
    for track in available:
        if track.id == wanted:
            return track
    raise TrackError(f"unknown track_id {wanted!r}; installed: {', '.join(t.id for t in available)}")


def schema_document() -> dict[str, Any]:
    try:
        return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"$schema": "https://json-schema.org/draft/2020-12/schema", "title": "track.v1"}


def pack_summary(track: Track) -> dict[str, Any]:
    weeks = [week for term in track.terms for week in term.weeks]
    return {
        "id": track.id,
        "name": track.name,
        "audience": track.audience,
        "length_weeks": track.length_weeks,
        "hours_per_week": track.hours_per_week,
        "terms": [
            {"number": term.number, "name": term.name, "weeks": [w.number for w in term.weeks]}
            for term in track.terms
        ],
        "weeks": len(weeks),
        "sessions": len(weeks) * SESSIONS_PER_WEEK,
        "weights": {
            "memos": track.weights.memos,
            "defenses": track.weights.defenses,
            "capstone": track.weights.capstone,
        },
        "bands": dict(track.rubric.bands),
        "criteria": [criterion.name for criterion in track.rubric.criteria],
        "deliverables": [
            {"week": week.number, "title": week.deliverable.title, "pages": week.deliverable.pages}
            for week in weeks
        ],
    }


def parse_start(value: Any) -> date:
    text = str(value or "").strip()
    if not text:
        return date.today()
    try:
        return date.fromisoformat(text[:10])
    except ValueError as exc:
        raise ValueError(f"start_date must be an ISO date, got {text!r}") from exc


def parse_scores(value: Any) -> list[int | None]:
    if isinstance(value, (list, tuple)):
        parts = list(value)
    else:
        parts = [p for p in re.split(r"[,\s]+", str(value or "").strip()) if p]
    scores: list[int | None] = []
    for part in parts:
        if part in ("", None):
            scores.append(None)
            continue
        try:
            scores.append(int(part))
        except (TypeError, ValueError):
            scores.append(None)
    return scores


def session_for(kind: str, start: date, week_no: int) -> Session:
    wanted = (kind or "").strip() or "framework"
    for offset, session_kind, minutes in SESSION_TEMPLATE:
        if session_kind != wanted:
            continue
        week_number = max(1, int(week_no))
        day = week_start(start, week_number) + __import__("datetime").timedelta(days=offset)
        label = "Lab" if session_kind == "lab" else session_kind.replace("_", " ").title()
        return Session(
            week=week_number,
            kind=session_kind,
            offset=offset,
            minutes=minutes,
            date=day,
            name=label,
        )
    raise ValueError(f"unknown session kind: {wanted!r}")


def term_of(track: Track, week_no: int) -> Any:
    for term in track.terms:
        if any(week.number == week_no for week in term.weeks):
            return term
    return track.terms[-1]


def empty_state(track: Track, start: date) -> State:
    return State(track=track.id, start=start.isoformat(), data={})


def markdown_export(track: Track, start: date) -> str:
    return markdown(track, empty_state(track, start))


def backup_blob(track: Track, start: date) -> str:
    return backup(empty_state(track, start))


def restore_blob(text: str) -> State:
    return restore(text)


def sessions_for(track: Track, start: date) -> list[Session]:
    return sessions(start, track.length_weeks)


def current_week_for(start: date, today: date, length_weeks: int) -> int:
    return current_week(start, today, length_weeks)


def due_dates(track: Track, start: date) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for term in track.terms:
        for week in term.weeks:
            due = week_start(start, week.number) + __import__("datetime").timedelta(days=5)
            out.append(
                {
                    "week": week.number,
                    "term": term.number,
                    "due": due.isoformat(),
                    "title": week.deliverable.title,
                }
            )
    return out


def defense_dates(track: Track, start: date) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for term in track.terms:
        if not term.weeks:
            continue
        last = max(week.number for week in term.weeks)
        day = week_start(start, last) + __import__("datetime").timedelta(days=6)
        out.append({"term": term.number, "week": last, "date": day.isoformat()})
    return out


def mode_name(kind: str) -> str:
    mode = mode_for_kind(kind)
    return getattr(mode, "value", str(mode))
