"""Reasoner system prompt: state the plan JSON contract, no invented data."""

from __future__ import annotations

import json
from typing import Any, List


def build_reasoner_prompt(session: Any, request: str, excerpts: List[Any] | None = None) -> str:
    state = getattr(session, "data", None) if session is not None else None
    return (
        "You are the resident engineer for a Melbourne construction site.\n"
        "Answer only from the supplied project state and excerpts.\n"
        "Reply with JSON {\"steps\": [...]} describing computations to run, "
        "or an empty steps list when no computation is needed.\n"
        "REQUEST: %s\nSTATE: %s\nEXCERPTS: %s"
        % (request, json.dumps(state or {}, default=str), json.dumps(excerpts or [], default=str))
    )
