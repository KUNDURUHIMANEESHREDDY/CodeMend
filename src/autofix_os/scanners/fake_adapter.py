"""Fake scanner adapter for testing orchestration."""

from __future__ import annotations

import time
from typing import Any

from autofix_os.scanners.adapter import ScannerResult


class FakeScannerAdapter:
    def __init__(self, name: str = "fake", available: bool = True, findings: list[dict[str, Any]] | None = None, fail: bool = False, delay: float = 0.0):
        self.name = name
        self._available = available
        self._findings = findings or []
        self._fail = fail
        self._delay = delay
        self.version = "1.0.0"

    def is_available(self) -> bool:
        return self._available

    def run(self, repo_path: str, timeout: int = 300) -> ScannerResult:
        if self._delay:
            time.sleep(self._delay)
        if not self._available:
            return ScannerResult(scanner_name=self.name, scanner_version=None, status="not_installed", findings=[], error="scanner not installed")
        if self._fail:
            return ScannerResult(scanner_name=self.name, scanner_version=self.version, status="failed", findings=[], error="simulated failure")
        return ScannerResult(scanner_name=self.name, scanner_version=self.version, status="completed", findings=list(self._findings))