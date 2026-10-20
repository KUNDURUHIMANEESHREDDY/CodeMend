"""Deterministic fake adapter used by orchestration tests.

It is *not* part of any support matrix and must never be enabled in a real scan:
``spec.supported`` is ``False`` and the scanner id is namespaced under ``fake``.
"""

from __future__ import annotations

import time
from collections.abc import Mapping
from typing import Any

from autofix_os.scanners.adapter import (
    ScannerResult,
    ScannerSpec,
    ScannerStatus,
    failure_result,
)


class FakeScannerAdapter:
    """Scriptable adapter: choose availability, findings, failure and status."""

    def __init__(
        self,
        name: str = "fake",
        available: bool = True,
        findings: list[dict[str, Any]] | None = None,
        fail: bool = False,
        delay: float = 0.0,
        status: str | None = None,
        version: str = "1.0.0",
        reason: str | None = None,
        raw_stdout: str = "",
    ):
        self.name = name
        self._available = available
        self._findings = findings or []
        self._fail = fail
        self._delay = delay
        self._status = status
        self._reason = reason
        self._raw_stdout = raw_stdout
        self.version = version
        self.spec = ScannerSpec(
            scanner_id=name,
            display_name=f"Fake ({name})",
            category="test",
            capabilities=("test_double",),
            executable="fake",
            supported=False,
            notes="Test double; never part of the supported matrix.",
        )

    def is_available(self) -> bool:
        return self._available

    def run(
        self,
        repo_path: str,
        timeout: int = 300,
        *,
        languages: Mapping[str, Any] | None = None,
    ) -> ScannerResult:
        if self._delay:
            time.sleep(self._delay)
        if self._status is not None:
            return ScannerResult(
                scanner_name=self.name,
                scanner_version=self.version,
                status=self._status,
                findings=list(self._findings),
                error=self._reason,
                reason=self._reason,
                raw_stdout=self._raw_stdout,
            )
        if not self._available:
            return failure_result(
                self.name,
                status=ScannerStatus.NOT_INSTALLED,
                error="scanner not installed",
                version=None,
                reason="scanner not installed",
            )
        if self._fail:
            return failure_result(
                self.name,
                status=ScannerStatus.FAILED,
                error="simulated failure",
                version=self.version,
                reason="simulated failure",
            )
        return ScannerResult(
            scanner_name=self.name,
            scanner_version=self.version,
            status=ScannerStatus.COMPLETED.value,
            findings=list(self._findings),
            raw_stdout=self._raw_stdout,
        )
