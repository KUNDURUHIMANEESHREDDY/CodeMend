"""Pydantic models for normalized findings."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class FindingEvidence(BaseModel):
    raw: dict[str, Any] | None = None
    references: list[str] = Field(default_factory=list)


class Finding(BaseModel):
    id: str | None = None
    repository_id: str | None = None
    analysis_run_id: str | None = None
    fingerprint: str
    category: str
    rule_id: str
    title: str
    description: str | None = None
    severity: str  # critical, high, medium, low, info
    confidence: str  # high, medium, low
    status: str = "discovered"
    file_path: str | None = None
    start_line: int | None = None
    end_line: int | None = None
    source_scanner: str
    source_evidence: dict[str, Any] | None = None
    scanner_version: str | None = None
    commit_sha: str | None = None
    first_seen_at: datetime | None = None
    last_seen_at: datetime | None = None


class FindingCreate(BaseModel):
    repository_id: str
    analysis_run_id: str | None = None
    fingerprint: str
    category: str
    rule_id: str
    title: str
    description: str | None = None
    severity: str
    confidence: str
    file_path: str | None = None
    start_line: int | None = None
    end_line: int | None = None
    source_scanner: str
    source_evidence: dict[str, Any] | None = None
    scanner_version: str | None = None