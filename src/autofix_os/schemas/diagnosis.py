"""Diagnosis schemas for finding assessment and root-cause analysis."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field


class FindingAssessment(StrEnum):
    VALID = "valid"
    FALSE_POSITIVE = "false_positive"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


class RootCauseAnalysis(BaseModel):
    summary: str
    failure_mechanism: str
    affected_components: list[str] = Field(default_factory=list)
    affected_files: list[str] = Field(default_factory=list)
    affected_symbols: list[str] = Field(default_factory=list)


class DiagnosisReport(BaseModel):
    finding_id: str
    rule_id: str
    assessment: FindingAssessment
    confidence: float = Field(ge=0.0, le=1.0)
    root_cause: RootCauseAnalysis | None = None
    explanation: str
    supporting_evidence: list[str] = Field(default_factory=list)
    recommended_action: str = Field(
        default="proceed_to_plan",
        description="Recommended next action: 'proceed_to_plan', 'dismiss_false_positive', or 'request_more_information'",
    )
