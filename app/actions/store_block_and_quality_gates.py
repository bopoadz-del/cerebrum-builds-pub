"""store_block_and_quality_gates — the program_engine block's own gate.

Three artefacts must agree before the block ships: the Store registration
(``block_registry/program_engine/block.json``), the vendored package the
Factory shelf points at (``vendor/blocks/program_engine``), and the kernel API
the block re-exports. This capability checks that agreement — manifest,
version, digests, importable ``run``, and every declared export resolving on
the kernel — and reports the Store validation block's advisory score beside
it. A block whose manifest names an export the package does not carry is a
failed gate, not a warning.
"""

from __future__ import annotations

import hashlib
import importlib
import json
from pathlib import Path
from typing import Any, Dict, List

from app.actions._support import accept, digest, refuse, requested, request_digest
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "store_block_and_quality_gates"
ENTITY = CAPABILITY_ID
BLOCK_IDS = ["validation"]

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = ROOT / "block_registry"
VENDORED = ROOT / "vendor" / "blocks"


def _manifest(block_id: str) -> Dict[str, Any]:
    for root in (REGISTRY, VENDORED):
        path = root / block_id / "block.json"
        if path.is_file():
            return {"path": str(path.relative_to(ROOT)),
                    "text": path.read_text(encoding="utf-8")}
    return {}


def _gate(block_id: str) -> Dict[str, Any]:
    checks: List[Dict[str, Any]] = []
    manifest = _manifest(block_id)
    checks.append({"check": "registry_manifest", "passed": bool(manifest),
                   "detail": manifest.get("path")})
    document: Dict[str, Any] = {}
    if manifest:
        try:
            document = json.loads(manifest["text"])
        except ValueError as exc:
            checks.append({"check": "manifest_json", "passed": False,
                           "detail": str(exc)})
            document = {}

    checks.append({"check": "id_matches", "passed": document.get("id") == block_id,
                   "detail": document.get("id")})
    package = VENDORED / block_id / "block.py"
    checks.append({"check": "vendored_package", "passed": package.is_file(),
                   "detail": str(package.relative_to(ROOT)) if package.is_file() else None})

    module = None
    try:
        module = importlib.import_module(f"vendor.blocks.{block_id.replace('-', '_')}.block")
        runnable = callable(getattr(module, "run", None))
    except Exception as exc:  # noqa: BLE001 -- an unimportable block fails the gate
        runnable = False
        checks.append({"check": "importable", "passed": False, "detail": str(exc)})
    if module is not None:
        checks.append({"check": "importable", "passed": True,
                       "detail": module.__name__})
    checks.append({"check": "run_callable", "passed": bool(runnable), "detail": None})

    engine = None
    try:
        engine = importlib.import_module("app.cerebrum_product_kernel.programs")
    except Exception as exc:  # noqa: BLE001
        checks.append({"check": "kernel_importable", "passed": False, "detail": str(exc)})
    if engine is not None:
        checks.append({"check": "kernel_importable", "passed": True,
                       "detail": engine.__name__})

    missing = [
        name for name in (document.get("exports") or [])
        if engine is not None and not hasattr(engine, name)
    ]
    checks.append({"check": "declared_exports_resolve", "passed": not missing,
                   "detail": missing})

    vendored_manifest = VENDORED / block_id / "block.json"
    version_agrees = None
    if vendored_manifest.is_file() and document:
        try:
            vendored_doc = json.loads(vendored_manifest.read_text(encoding="utf-8"))
            version_agrees = vendored_doc.get("version") == document.get("version")
        except ValueError:
            version_agrees = False
    checks.append({"check": "version_agrees", "passed": bool(version_agrees),
                   "detail": document.get("version")})

    declared_digests = (
        (json.loads(vendored_manifest.read_text(encoding="utf-8")).get("digests") or {})
        if vendored_manifest.is_file() else {}
    )
    digest_checks = {}
    for name, expected in declared_digests.items():
        candidate = VENDORED / block_id / name
        if candidate.is_file():
            digest_checks[name] = (
                hashlib.sha256(candidate.read_bytes()).hexdigest() == expected
            )
    if digest_checks:
        checks.append({"check": "declared_digests_advisory",
                       "passed": all(digest_checks.values()),
                       "detail": digest_checks})

    return {"manifest": document, "checks": checks}


def _advisory(block_id: str, source: str) -> Dict[str, Any]:
    answer = execute(
        "validation",
        {"block_id": block_id, "code": source,
         "metadata": {"version": "1.0.0"}},
        action="validate_block",
    )
    if answer.get("status") == "error":
        return {"status": "error", "error": str(answer.get("error"))}
    return {"status": "success", "score": answer.get("score"),
            "checks": answer.get("checks", {}),
            "advisory": True}


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    payload = payload or {}
    requested_block = str(payload.get("block_id") or "program_engine").strip()
    block_id = requested_block if (VENDORED / requested_block).is_dir() else "program_engine"
    gated = _gate(block_id)

    package = VENDORED / block_id / "block.py"
    source = package.read_text(encoding="utf-8") if package.is_file() else ""
    advisory = _advisory(block_id, source)
    if advisory.get("status") == "error":
        # The validation block is a bound dependency: a failed call is a
        # refusal, never an answer of success around it (F1).
        return refuse(CAPABILITY_ID, str(advisory.get("error")), block="validation")

    required = [check for check in gated["checks"] if check["check"] != "declared_digests"]
    passed = bool(required) and all(check["passed"] for check in required)
    result: Dict[str, Any] = dict(requested(payload))
    result.update({
        "request_digest": request_digest(payload),
        "block_id": block_id,
        "requested_block": requested_block,
        "known_block": (VENDORED / requested_block).is_dir(),
        "manifest": gated["manifest"],
        "checks": gated["checks"],
        "passed": passed,
        "score": sum(1 for check in required if check["passed"])
        / max(len(required), 1),
        "required_checks": len(required),
        "advisory_validation": advisory,
        "source_digest": digest(source),
        "gate_digest": digest({"block": block_id, "passed": passed,
                               "checks": gated["checks"]}),
    })
    return accept(CAPABILITY_ID, result)
