"""Route manifest: the entity each capability route persists to."""

from __future__ import annotations

from app.models import MODELS, entity_of

ROUTE_ENTITIES = {capability_id: entity_of(capability_id) for capability_id in MODELS}

CAPABILITY_PATHS = {capability_id: "/v1/" + capability_id for capability_id in MODELS}
