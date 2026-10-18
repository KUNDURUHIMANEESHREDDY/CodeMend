"""Semgrep scanner adapter."""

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


class SemgrepAdapter:
    name = "semgrep"

    def __init__(self, semgrep_bin: str = "semgrep", broker: Any = None):
        self.semgrep_bin = semgrep_bin
        self.broker = broker
        self.version: str | None = None

    def is_available(self) -> bool:
        res = _run(self.broker, [self.semgrep_bin, "--version"], Path("."), 10)
        if res.exit_code != 0:
            return False
        self.version = (res.stdout or res.stderr).strip()
        return True

    def run(self, repo_path: str, timeout: int = 300) -> ScannerResult:
        if not self.is_available():
            return ScannerResult(scanner_name=self.name, scanner_version=None, status="not_installed", findings=[], error="semgrep not installed")
        cwd = Path(repo_path)
        res = _run(self.broker, [self.semgrep_bin, "scan", "--json", "--quiet", "."], cwd, timeout)
        if res.timed_out:
            return ScannerResult(scanner_name=self.name, scanner_version=self.version, status="timed_out", findings=[], error="timeout", duration_seconds=res.duration_seconds)
        if res.exit_code not in (0, 1, 2):
            return ScannerResult(scanner_name=self.name, scanner_version=self.version, status="failed", findings=[], error=res.stderr.strip() or f"exit {res.exit_code}", duration_seconds=res.duration_seconds)
        findings: list[dict[str, Any]] = []
        try:
            data = json.loads(res.stdout) if res.stdout.strip() else {}
        except json.JSONDecodeError:
            return ScannerResult(scanner_name=self.name, scanner_version=self.version, status="failed", findings=[], error="malformed output", duration_seconds=res.duration_seconds)
        for item in (data.get("results") or []):
            extra = item.get("extra", {}) or {}
            sev = (extra.get("severity") or "WARNING").upper()
            severity = {"ERROR": "high", "WARNING": "medium", "INFO": "low"}.get(sev, "medium")
            loc = item.get("start", {}) or {}
            findings.append({
                "category": "security",
                "rule_id": item.get("check_id", "SEMGREP"),
                "title": extra.get("message", "semgrep finding"),
                "description": extra.get("message"),
                "severity": severity,
                "confidence": "high",
                "file_path": item.get("path"),
                "start_line": loc.get("line"),
                "end_line": (item.get("end", {}) or {}).get("line"),
                "evidence": {"semgrep": item},
            })
        return ScannerResult(scanner_name=self.name, scanner_version=self.version, status="completed", findings=findings, duration_seconds=res.duration_seconds)


SemgrepScanner = SemgrepAdapter
