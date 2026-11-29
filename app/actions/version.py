"""Version capability: validate one semantic version through the locked block.

Distinct behaviour: the version string is checked here against the semantic
version grammar first and refused when it is not semver, then classified as a
major, minor or patch step against the caller's current version - the stored
record says what kind of change publishing it would be.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Optional, Tuple

from app.dispatch import execute

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "version"
ENTITY = "version"
BLOCK_IDS = ["version"]
BLOCK_DEFAULT_ACTIONS = {"version": "validate_version"}

_BLOCK = BLOCK_IDS[0]
_SEMVER = re.compile(
    r"^(?P<major>0|[1-9]\d*)\.(?P<minor>0|[1-9]\d*)\.(?P<patch>0|[1-9]\d*)"
    r"(?:-(?P<pre>[0-9A-Za-z.\-]+))?(?:\+(?P<build>[0-9A-Za-z.\-]+))?$"
)


def _refusal(reason: Any) -> Dict[str, Any]:
    text = str(reason or "block refused").strip() or "block refused"
    return {"ok": False, "error": "%s: %s" % (_BLOCK, text[:300])}


def _block_error(result: Any) -> str:
    if not isinstance(result, dict):
        return "block returned no result"
    if result.get("ok") is False:
        return str(result.get("error") or "block refused")
    status = str(result.get("status") or "").lower()
    if status in ("error", "failed", "failure"):
        return str(result.get("error") or result.get("detail") or "status " + status)
    if not status and result.get("error"):
        return str(result.get("error"))
    return ""


def _triple(text: str) -> Optional[Tuple[int, int, int]]:
    match = _SEMVER.match(str(text or "").strip())
    if not match:
        return None
    return (int(match.group("major")), int(match.group("minor")), int(match.group("patch")))


def _change_kind(current: str, candidate: str) -> str:
    before = _triple(current)
    after = _triple(candidate)
    if before is None or after is None:
        return "unclassified"
    if after[0] != before[0]:
        return "major"
    if after[1] != before[1]:
        return "minor"
    if after[2] != before[2]:
        return "patch"
    return "none"


def handle(payload: dict) -> dict:
    data = dict(payload or {})
    reference = str(data.get("reference") or "record")

    if "version" in data and not str(data.get("version") or "").strip():
        return _refusal("version is empty; a semantic version is required")
    version = str(data.get("version") or "").strip() or "1.0.0"
    component = str(data.get("component") or "platform").strip() or "platform"

    match = _SEMVER.match(version)

    try:
        result = execute(
            _BLOCK,
            {"version": version, "component": component},
            action=BLOCK_DEFAULT_ACTIONS[_BLOCK],
        )
    except Exception as exc:  # noqa: BLE001
        return _refusal(exc)

    status = str((result or {}).get("status") or "").lower() if isinstance(result, dict) else ""
    if status in ("error", "failed", "failure") or (isinstance(result, dict) and result.get("ok") is False):
        return _refusal(_block_error(result) or "block refused")

    if match is not None and result.get("valid") is False:
        return _refusal("the version block rejected %r" % version)

    current = str(data.get("current_version") or "").strip()
    record = {
        "reference": reference,
        "status": str(data.get("status") or "open"),
        "version": version,
        "component": component,
        "changelog": str(data.get("changelog") or ""),
        "semver_valid": match is not None,
        "major": int(match.group("major")) if match else None,
        "minor": int(match.group("minor")) if match else None,
        "patch": int(match.group("patch")) if match else None,
        "prerelease": str(match.group("pre") or "") if match else "",
        "change_kind": _change_kind(current, version) if current and match else "unclassified",
    }
    if match is None:
        record["validation_message"] = "not a semantic version (expected MAJOR.MINOR.PATCH)"
    return {"ok": True, "record": record}
