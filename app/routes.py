"""The product's HTTP router and its declared save targets.

ROUTE_ENTITIES is the authoritative statement of which table each POST writes
to: the Factory's round-trip probe reads it, and the migration creates exactly
those tables.
"""

from __future__ import annotations

from app.routers.api import ROUTE_ENTITIES, router

__all__ = ["router", "ROUTE_ENTITIES"]
