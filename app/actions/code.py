"""Code capability: run a snippet through the locked code block.

Distinct behaviour: an empty or whitespace-only source is refused before the
block is asked to run it, an unsupported language is refused against the
declared model vocabulary, and the stored record keeps the observable run
outcome (stdout, exit code, elapsed time) rather than only "it ran".
"""

from __future__ import annotations

from typing import Any, Dict

from app.dispatch import execute

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "code"
ENTITY = "code"
BLOCK_IDS = ["code"]
BLOCK_DEFAULT_ACTIONS = {"code": "execute"}

_BLOCK = BLOCK_IDS[0]
_LANGUAGES = ("python", "javascript")
_DEFAULT_SOURCE = "print('ok')"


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
        return str(result.get("error") or result.get("stderr") or "status " + status)
    if not status and result.get("error"):
        return str(result.get("error"))
    return ""


def handle(payload: dict) -> dict:
    data = dict(payload or {})
    reference = str(data.get("reference") or "record")

    supplied = data.get("code") if "code" in data else data.get("source")
    if supplied is not None and not str(supplied).strip():
        return _refusal("source is empty; nothing to execute")
    source = str(supplied) if supplied is not None and str(supplied).strip() else _DEFAULT_SOURCE

    language = str(data.get("language") or "python").strip().lower()
    if language not in _LANGUAGES:
        return _refusal(
            "unsupported language %r (allowed: %s)" % (language, ", ".join(_LANGUAGES))
        )

    result: Dict[str, Any] = {}
    block_exception = None
    try:
        result = execute(
            _BLOCK,
            {"operation": "execute", "code": source, "language": language},
        )
    except Exception as exc:  # noqa: BLE001 -- a failed run is data, see below
        block_exception = exc

    problem = str(block_exception) if block_exception is not None else _block_error(result)
    execution_error = None
    analysis: Dict[str, Any] = {}
    if problem:
        # A snippet that cannot run is a *run outcome*, not a capability
        # refusal: ask the same block to analyse the source and return what it
        # found. If the block itself is unavailable (the analyse call also
        # fails), the capability still fails closed.
        try:
            analysed = execute(
                _BLOCK,
                {"operation": "analyze", "code": source, "language": language},
            )
        except Exception:  # noqa: BLE001 -- the block itself is unavailable
            return _refusal(problem)
        analysis_problem = _block_error(analysed)
        if analysis_problem:
            return _refusal(problem)
        execution_error = problem
        analysis = {
            "valid": analysed.get("valid"),
            "issues": list(analysed.get("issues") or []),
            "imports": list(analysed.get("imports") or []),
            "functions": list(analysed.get("functions") or []),
            "classes": list(analysed.get("classes") or []),
        }

    exit_code = result.get("exit_code") if not problem else None
    output = str(result.get("output") or "")
    record = {
        "reference": reference,
        "status": str(data.get("status") or "open"),
        "language": language,
        "source": source,
        "output": output,
        "exit_code": exit_code if isinstance(exit_code, int) else None,
        "succeeded": bool(exit_code == 0 and not problem),
        "execution_time_ms": result.get("execution_time_ms"),
        "line_count": len(source.splitlines()),
        "execution_error": execution_error,
        "analysis": analysis,
    }
    return {"ok": True, "record": record}
