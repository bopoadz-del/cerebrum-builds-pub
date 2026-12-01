"""version — publish and inspect a block version through the Store block.

The published version is the one the block registry declares for a known
block, or the caller's semantic version when it supplies one; a version string
that is not semver is reported as such instead of being silently replaced by a
constant. The release is content-addressed, so two different release requests
never answer as the same release.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional

from app.actions._support import accept, digest, refuse, requested, request_digest
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "version"
ENTITY = CAPABILITY_ID
BLOCK_IDS = ["version"]

_BLOCKS_ROOT = Path(__file__).resolve().parents[2] / "vendor" / "blocks"


def _declared_version(block_id: str) -> Optional[Dict[str, Any]]:
    """The version the installed block declares for itself, from block.json."""
    manifest = _BLOCKS_ROOT / block_id / "block.json"
    if not manifest.is_file():
        return None
    try:
        document = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return {
        "version": str(document.get("version") or ""),
        "id": document.get("id") or block_id,
        "trust_tier": document.get("trust_tier"),
        "digest": digest(manifest.read_text(encoding="utf-8")),
    }


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    payload = payload or {}
    block_id = str(payload.get("block_id") or "program_engine").strip()
    requested_version = str(payload.get("version") or "").strip()
    declared = _declared_version(block_id)
    verdict = execute("version", {"block_id": block_id, "version": requested_version},
                      action="validate_version")
    if verdict.get("status") == "error":
        return refuse(CAPABILITY_ID, str(verdict.get("error")), block="version")
    requested_valid = bool(verdict.get("valid"))

    if requested_valid:
        published_version = requested_version
        release_type = "requested"
    elif declared and declared.get("version"):
        published_version = declared["version"]
        release_type = "declared"
    else:
        # Nothing to publish: the block is unknown and the caller gave no
        # semantic version. That is a decision, not a refusal — the request is
        # recorded and the answer says nothing was released.
        result = dict(requested(payload))
        result.update({
            "request_digest": request_digest(payload),
            "block_id": block_id,
            "requested_version": requested_version or None,
            "requested_valid": False,
            "version": None,
            "block_verdict": {"valid": requested_valid,
                             "error": verdict.get("error")},
            "release_type": "none",
            "published": False,
            "registry": None,
            "reason": "unknown block and no semantic version supplied",
            "release_id": None,
            "release_digest": digest({"block": block_id,
                                      "requested": requested_version,
                                      "published": False}),
        })
        return accept(CAPABILITY_ID, result)

    answer = execute("version", {"block_id": block_id, "version": published_version},
                     action="publish_version")
    if answer.get("status") == "error" or answer.get("error"):
        return refuse(CAPABILITY_ID, str(answer.get("error")), block="version")

    release_id = digest({"block": block_id, "version": published_version,
                         "requested": requested_version})
    result = dict(requested(payload))
    result.update({
        "request_digest": request_digest(payload),
        "block_id": block_id,
        "requested_version": requested_version or None,
        "requested_valid": requested_valid,
        "version": answer.get("version", published_version),
        "release_type": release_type,
        "published": bool(answer.get("published", False)),
        "registry": declared,
        "release_id": release_id,
        "release_digest": digest({"release_id": release_id,
                                  "stored": answer.get("version"),
                                  "block_digest": (declared or {}).get("digest")}),
    })
    return accept(CAPABILITY_ID, result)
