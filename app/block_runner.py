"""Thin wrapper over factory_stamped.store_blocks: run and load.

Blocks are synchronous and may wait on disk or the network, so from async routes they run
in a worker thread. A block's status error or raised RuntimeError becomes BlockError with
the block's own reason, never a bare server error.
"""

from __future__ import annotations

import asyncio
from typing import Any

from factory_stamped.store_blocks import load as _load
from factory_stamped.store_blocks import run as _run


class BlockError(RuntimeError):
    """A Store block refused or failed; the message is the block's own reason."""

    def __init__(self, block_id: str, reason: str, result: dict[str, Any] | None = None) -> None:
        self.block_id = block_id
        self.reason = reason
        self.result = result or {}
        super().__init__(f"{block_id}: {reason}")


def load(block_id: str):
    """The block's module (its classes and transaction context)."""
    return _load(block_id)


def run_sync(block_id: str, **kwargs: Any) -> Any:
    try:
        out = _run(block_id, **kwargs)
    except Exception as exc:  # block raised its own refusal/failure
        raise BlockError(block_id, str(exc)) from exc
    if isinstance(out, dict) and out.get("status") == "error":
        reason = out.get("error") or out.get("detail") or "the block refused the call"
        raise BlockError(block_id, str(reason), out)
    return out


async def run_block(block_id: str, **kwargs: Any) -> Any:
    """Run a block in a worker thread so an async route is not held up."""
    return await asyncio.to_thread(run_sync, block_id, **kwargs)


def run_raw(block_id: str, **kwargs: Any) -> Any:
    """Run a block and give back its answer, error status included."""
    try:
        return _run(block_id, **kwargs)
    except Exception as exc:
        return {"status": "error", "error": str(exc)}


async def run_raw_async(block_id: str, **kwargs: Any) -> Any:
    return await asyncio.to_thread(run_raw, block_id, **kwargs)
