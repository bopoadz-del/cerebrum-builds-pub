"""Schedule computations.

Programme and scheduling are explicitly out of scope for this prototype;
these functions return empty computed structures rather than inventing a
schedule, and are used only when a caller supplies activities.
"""

from __future__ import annotations

from typing import Any, Dict, List, Tuple

from pydantic import BaseModel, Field

from app.schemas.cpm import CPMInput, CPMResult


class ResourceHistogram(BaseModel):
    periods: List[Dict[str, Any]] = Field(default_factory=list)
    total: float = 0.0


class GanttBar(BaseModel):
    activity_id: str
    start_day: float = 0.0
    duration_days: float = 0.0


def compute_cpm(cpm_input: CPMInput) -> CPMResult:
    return CPMResult(status="empty" if not cpm_input.activities else "computed",
                     results=[], duration_days=0.0)


def resource_histogram(results, activities, period_unit: str = "week") -> ResourceHistogram:
    return ResourceHistogram()


def gantt_data(results) -> List[GanttBar]:
    return []


def compress_schedule(cpm_input: CPMInput, reductions: Dict[str, int]) -> Tuple[CPMInput, int]:
    return cpm_input, 0
