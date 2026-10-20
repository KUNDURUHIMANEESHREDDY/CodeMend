"""Pydantic models for normalized findings and their evidence provenance."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class EvidenceLocator(BaseModel):
    """Where the observation lives inside the raw scanner artifact."""

    path: str | None = None
    line: int | None = None
    end_line: int | None = None
    json_pointer: str | None = None


class SourceObservation(BaseModel):
    """One scanner observation of a finding (provenance is never discarded)."""

    scanner_name: str
    scanner_version: str | None = None
    rule_id: str
    tool_status: str | None = None
    artifact_id: str | None = None
    artifact_checksum: str | None = None
    locator: EvidenceLocator | None = None
    excerpt: str | None = None
    payload: dict[str, Any] | None = None
    is_primary: bool = True


class FindingEvidence(BaseModel):
    raw: dict[str, Any] | None = None
    references: list[str] = Field(default_factory=list)


class Finding(BaseModel):
    id: str | None = None
    repository_id: str | None = None
    analysis_run_id: str | None = None
    fingerprint: str
    rule_family: str | None = None
    category: str
    rule_id: str
    title: str
    description: str | None = None
    severity: str  # critical, high, medium, low, info
    confidence: str  # high, medium, low
    exploitability: str | None = None
    status: str = "discovered"
    file_path: str | None = None
    start_line: int | None = None
    end_line: int | None = None
    start_column: int | None = None
    end_column: int | None = None
    symbol: str | None = None
    remediation: str | None = None
    source_scanner: str
    source_evidence: dict[str, Any] | None = None
    scanner_version: str | None = None
    commit_sha: str | None = None
    sources_count: int = 1
    #: Every scanner observation that contributed to this (grouped) finding.
    sources: list[SourceObservation] = Field(default_factory=list)
    first_seen_at: datetime | None = None
    last_seen_at: datetime | None = None


class FindingCreate(BaseModel):
    repository_id: str
    analysis_run_id: str | None = None
    fingerprint: str
    rule_family: str | None = None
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
