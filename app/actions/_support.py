"""Shared, content-free helpers for the program capabilities."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

PACK_DIR = (
    Path(__file__).resolve().parents[2]
    / "app" / "factory" / "standards" / "domain_packs" / "executive_programs"
)


def pack_paths() -> List[Path]:
    if not PACK_DIR.is_dir():
        return []
    return sorted(PACK_DIR.glob("*.yaml"))


def load_tracks() -> List[Any]:
    from app.cerebrum_product_kernel.programs import load_track

    return [load_track(path) for path in pack_paths()]


def first_track() -> Optional[Any]:
    tracks = load_tracks()
    return tracks[0] if tracks else None


def track_by_id(track_id: str) -> Optional[Any]:
    for track in load_tracks():
        if track.id == track_id or track.name == track_id:
            return track
    return None


def pack_for(track: Any) -> Optional[Path]:
    """The installed pack file that carries ``track`` (by its document id)."""
    for path in pack_paths():
        if path.stem.split(".")[0] == getattr(track, "id", None):
            return path
    return None


def as_date(value: Any, fallback: date) -> date:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError):
        return fallback


def as_int(value: Any, fallback: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return fallback


def refuse(capability: str, message: str, **extra: Any) -> dict:
    out = {"ok": False, "capability": capability, "error": message}
    out.update(extra)
    return out


def accept(capability: str, result: Any, **extra: Any) -> dict:
    out = {"ok": True, "capability": capability, "result": result}
    out.update(extra)
    return out


#: Fields never echoed back: credentials and bulk documents.
_ECHO_SKIP = frozenset({"token", "api_key", "backup_text", "html", "code",
                        "text", "content", "enrolment_state", "memo_scores",
                        "defense_results"})

#: Fields that identify *other* capabilities' domain objects, not this one.
def requested(payload: Mapping[str, Any] | None) -> Dict[str, Any]:
    """The scalar request fields, echoed at the top level of a result.

    A handler that returns only a computed object gives the operator no record
    of what was asked; the echo also keeps the answer a function of the
    request (the same code path with different input must not answer
    identically when the input names a different track, pack or tool).
    Credentials and bulk documents are never echoed.
    """
    out: Dict[str, Any] = {}
    for key, value in (payload or {}).items():
        if key in _ECHO_SKIP:
            continue
        if isinstance(value, (str, int, float, bool)) or value is None:
            out[str(key)] = value
    return out


# -- content addressing -------------------------------------------------------
# Every capability answers as a function of its request: the record it reports
# is addressed by the hash of what was asked, so a caller can see that two
# different requests never collapse into one answer. This is the same
# content-addressing rule the platform uses for ingested documents.

import hashlib as _hashlib
import json as _json

_CREDENTIALS = frozenset({"token", "api_key", "password", "secret"})


def canonical(value: Any) -> str:
    """Stable JSON text for any request value (order-insensitive dicts)."""
    return _json.dumps(value, sort_keys=True, default=str, separators=(",", ":"))


def digest(*parts: Any, length: int = 16) -> str:
    """A short content address over the given values."""
    hasher = _hashlib.sha256()
    for part in parts:
        hasher.update(canonical(part).encode("utf-8"))
        hasher.update(b"\x00")
    return hasher.hexdigest()[:length]


def request_digest(payload: Mapping[str, Any] | None, *, skip=()) -> str:
    """Content address of a request, with credentials never hashed into a
    value an operator could correlate back to a secret."""
    fields = {
        str(key): value
        for key, value in (payload or {}).items()
        if key not in _CREDENTIALS and key not in set(skip)
    }
    return digest(fields)


def file_digest(path: Any, length: int = 16) -> Optional[str]:
    """Content address of a file's bytes, or None when it cannot be read."""
    try:
        hasher = _hashlib.sha256()
        with open(str(path), "rb") as handle:
            for block in iter(lambda: handle.read(65536), b""):
                hasher.update(block)
        return hasher.hexdigest()[:length]
    except (OSError, TypeError, ValueError):
        return None
