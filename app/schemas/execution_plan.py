"""Execution-plan schema for the vendored project reasoner."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class PlanStep(BaseModel):
    type: str
    output_key: Optional[str] = None
    args: Dict[str, Any] = Field(default_factory=dict)


class ExecutionPlan(BaseModel):
    steps: List[PlanStep] = Field(default_factory=list)


class StepResult(BaseModel):
    type: str
    output_key: Optional[str] = None
    status: str = "success"
    output: Any = None
    error: Optional[str] = None


class PlanRunResult(BaseModel):
    status: str
    step_results: List[StepResult] = Field(default_factory=list)
