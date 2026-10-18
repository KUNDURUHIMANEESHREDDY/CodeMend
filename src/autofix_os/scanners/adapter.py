"""Scanner adapter interface and data structures."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class ScannerResult:
    scanner_name: str
    scanner_version: str | None
    status: str  # completed | not_installed | failed | skipped
    findings: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None
    duration_seconds: float | None = None


class ScannerAdapter(Protocol):
    name: str

    def is_available(self) -> bool: ...

    def run(self, repo_path: str, timeout: int = 300) -> ScannerResult: ...