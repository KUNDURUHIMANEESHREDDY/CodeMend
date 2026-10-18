"""Schemas for repair outcome summaries and verification records."""

from __future__ import annotations

from typing import Any
from pydantic import BaseModel, Field


class OutcomeSummary(BaseModel):
    task_id: str
    attempt_id: str
    status: str = Field(description="Final task status: 'verified', 'rejected', 'unresolved', 'failed'")
    changed_files: list[str] = Field(default_factory=list)
    diff_hash: str | None = None
    checks_summary: dict[str, str] = Field(
        default_factory=dict,
        description="Map of check_type -> status ('passed', 'failed', 'skipped', 'inconclusive')",
    )
    reason: str
    cost_cents: float = 0.0
    tokens_used: int = 0
