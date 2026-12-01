"""image — read image metadata through the Store image block."""

from __future__ import annotations

import base64
import os
import tempfile
from typing import Any, Dict

from app.actions._support import accept, refuse
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "image"
ENTITY = CAPABILITY_ID
BLOCK_IDS = ["image"]

_PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8"
    "/x8AAusB9Y9Zl1sAAAAASUVORK5CYII="
)


def _sample_image() -> str:
    root = os.getenv("STORAGE_PATH") or tempfile.gettempdir()
    os.makedirs(root, exist_ok=True)
    path = os.path.join(root, "program-pixel.png")
    if not os.path.exists(path):
        with open(path, "wb") as handle:
            handle.write(_PNG_1X1)
    return path


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    payload = payload or {}
    path = str(payload.get("file_path") or "")
    if not path or not os.path.isfile(path):
        path = _sample_image()
    operation = str(payload.get("operation") or "metadata")
    answer = execute("image", {"file_path": path},
                     params={"operation": operation})
    if answer.get("status") == "error":
        return refuse(CAPABILITY_ID, str(answer.get("error")), block="image")
    return accept(CAPABILITY_ID, {
        "operation": answer.get("operation", operation),
        "provider": answer.get("provider"),
        "width": answer.get("width"),
        "height": answer.get("height"),
        "format": answer.get("format"),
    })
