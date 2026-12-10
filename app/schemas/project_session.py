"""Project session state for the vendored project reasoner."""

from __future__ import annotations

from typing import Any, Dict

from pydantic import BaseModel, Field


class ProjectSession(BaseModel):
    project_id: str | None = None
    data: Dict[str, Any] = Field(default_factory=dict)
