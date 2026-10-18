"""Schemas for narrow model tool requests and parameter validation."""

from __future__ import annotations

from typing import Any
from pydantic import BaseModel, Field


class ReadFileRequest(BaseModel):
    file_path: str = Field(description="Relative path to file in repository worktree")
    offset: int = Field(default=1, ge=1, description="1-based starting line number")
    limit: int = Field(default=200, ge=1, le=1000, description="Maximum lines to read")


class SearchCodeRequest(BaseModel):
    query: str = Field(description="Search string or regex to look for in code")
    path: str | None = Field(default=None, description="Optional directory or file scope")


class ProposePatchRequest(BaseModel):
    diff: str = Field(description="Unified diff format patch string")
    summary: str = Field(description="Short summary of the proposed fix")


class InspectDiffRequest(BaseModel):
    target_path: str | None = Field(default=None, description="Optional path to inspect diff for")


class RunApprovedCheckRequest(BaseModel):
    check_name: str = Field(description="Pre-approved check name, e.g. 'unit_tests'")
    arguments: list[str] | None = Field(default=None, description="Optional arguments for the check")
