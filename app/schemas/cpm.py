"""CPM input/output schemas (the scheduling plan is out of scope here)."""

from __future__ import annotations

from typing import Any, Dict, List

from pydantic import BaseModel, Field


class CPMInput(BaseModel):
    activities: List[Dict[str, Any]] = Field(default_factory=list)
    project_id: str | None = None


class CPMResult(BaseModel):
    status: str = "empty"
    results: List[Dict[str, Any]] = Field(default_factory=list)
    duration_days: float = 0.0
