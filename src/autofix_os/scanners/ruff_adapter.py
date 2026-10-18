"""Ruff scanner adapter (real)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from autofix_os.scanners.adapter import ScannerResult
from autofix_os.scanners.broker import run_command as _default_run


def _run(broker, command, cwd, timeout):
    if callable(broker):
        return broker(command, cwd=cwd, timeout=timeout)
    if broker is None:
        return _default_run(command, cwd=cwd, timeout=timeout)
    if hasattr(broker, "run_command"):
        return broker.run_command(command, cwd=cwd, timeout=timeout)
    if hasattr(broker, "run"):
        return broker.run(command, cwd=cwd, timeout=timeout)
    return _default_run(command, cwd=cwd, timeout=timeout)


class RuffAdapter:
    name = "ruff"
    version: str | None = None

    def __init__(self, ruff_bin: str = "ruff", broker: Any = None):
        self.ruff_bin = ruff_bin
        self.broker = broker

    def is_available(self) -> bool:
        res = _run(self.broker, [self.ruff_bin, "--version"], cwd=Path("."), timeout=10)
        if res.exit_code != 0:
            return False
        self.version = res.stdout.strip() or res.stderr.strip()
        return True

    def run(self, repo_path: str, timeout: int = 300) -> ScannerResult:
        if not self.is_available():
            return ScannerResult(scanner_name=self.name, scanner_version=None, status="not_installed", findings=[], error="ruff not installed")
        cwd = Path(repo_path)
        res = _run(self.broker, [self.ruff_bin, "check", "--output-format", "json", "."], cwd=cwd, timeout=timeout)
        if res.timed_out:
            return ScannerResult(scanner_name=self.name, scanner_version=self.version, status="timed_out", findings=[], error="timeout", duration_seconds=res.duration_seconds)
        # ruff exits 1 when findings present, 0 when clean; other codes indicate failure
        if res.exit_code not in (0, 1):
            return ScannerResult(scanner_name=self.name, scanner_version=self.version, status="failed", findings=[], error=res.stderr.strip() or f"exit {res.exit_code}", duration_seconds=res.duration_seconds)
        findings: list[dict[str, Any]] = []
        try:
            data = json.loads(res.stdout) if res.stdout.strip() else []
        except json.JSONDecodeError:
            return ScannerResult(scanner_name=self.name, scanner_version=self.version, status="failed", findings=[], error="malformed output", duration_seconds=res.duration_seconds)
        for item in data:
            loc = item.get("location", {}) or {}
            findings.append({
                "category": "code_quality",
                "rule_id": item.get("code", "RUFF"),
                "title": item.get("message", "ruff finding"),
                "description": item.get("message"),
                "severity": "medium",
                "confidence": "high",
                "file_path": item.get("filename"),
                "start_line": loc.get("row"),
                "end_line": loc.get("row"),
                "evidence": {"ruff": item},
            })
        return ScannerResult(scanner_name=self.name, scanner_version=self.version, status="completed", findings=findings, duration_seconds=res.duration_seconds)


RuffScanner = RuffAdapter