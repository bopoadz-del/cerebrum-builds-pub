"""Store registration shim for the program_engine block.

The engine itself is the vendored Store block; this package only re-exports
its ``run`` so the block registry entry and the Factory shelf point at the
same implementation. No kernel code is duplicated here.
"""

from vendor.blocks.program_engine.block import run  # noqa: F401

__all__ = ["run"]
