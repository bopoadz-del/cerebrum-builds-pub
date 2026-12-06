"""Image capability: local metadata / OCR / analysis over a real image.

The caller may supply a path. When none is supplied the handler creates a
small synthetic image and marks it ``synthetic_source`` so the store never
pretends a customer upload was analysed.
"""

from __future__ import annotations

import base64
import os
import tempfile
from typing import Any, Dict, Tuple

from app.actions._common import block_failure, fail
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "image"
ENTITY = "image"
BLOCK_IDS = ["image"]
BLOCK_DEFAULT_ACTIONS: Dict[str, str] = {}

_PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def _synthetic_image() -> str:
    try:
        from PIL import Image

        handle, path = tempfile.mkstemp(prefix="platform-image-", suffix=".png")
        os.close(handle)
        Image.new("RGB", (8, 8), (240, 240, 240)).save(path)
        return path
    except Exception:
        handle, path = tempfile.mkstemp(prefix="platform-image-", suffix=".png")
        with os.fdopen(handle, "wb") as fh:
            fh.write(_PNG_1X1)
        return path


def handle(payload: Dict[str, Any] | None) -> Dict[str, Any]:
    payload = payload if isinstance(payload, dict) else {}
    operation = str(payload.get("operation") or "metadata")
    supplied = str(payload.get("file_path") or "")
    created = None
    if supplied and os.path.isfile(supplied):
        path = supplied
    else:
        path = _synthetic_image()
        created = path
    try:
        answer = execute(
            "image",
            {"file_path": path},
            action=BLOCK_DEFAULT_ACTIONS.get("image"),
            operation=operation,
        )
    finally:
        if created:
            try:
                os.unlink(created)
            except OSError:
                pass
    if block_failure(answer):
        return fail(answer)
    record = {"file_path": supplied or "synthetic://1x1", "operation": operation}
    return {
        "ok": True,
        "record": record,
        "id": None,
        "synthetic_source": bool(created),
        "result": answer,
    }
