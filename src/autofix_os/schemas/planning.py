"""Repair plan schemas for structured patch design and verification planning."""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, Field


class PlannedFileChange(BaseModel):
    file_path: str
    change_type: Literal["modify", "create", "delete"] = "modify"
    description: str
    estimated_lines_changed: int = Field(default=1, ge=0)


class VerificationStep(BaseModel):
    step_name: str
    check_type: str = Field(
        description="Type of check: 'unit_test', 'scanner_rescan', 'diff_policy', 'command'"
    )
    command: list[str] | str | None = None
    required: bool = True
    description: str | None = None


class RepairPlan(BaseModel):
    plan_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    finding_id: str
    strategy: str
    rationale: str
    proposed_changes: list[PlannedFileChange] = Field(default_factory=list)
    verification_plan: list[VerificationStep] = Field(default_factory=list)
    potential_side_effects: list[str] = Field(default_factory=list)
    rollback_criteria: list[str] = Field(default_factory=list)
    estimated_risk: Literal["low", "medium", "high"] = "low"
