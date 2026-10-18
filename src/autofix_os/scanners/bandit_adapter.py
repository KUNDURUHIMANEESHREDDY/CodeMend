"""Bandit scanner adapter (Python security)."""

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


class BanditAdapter:
    name = "bandit"

    def __init__(self, bandit_bin: str = "bandit", broker: Any = None):
        self.bandit_bin = bandit_bin
        self.broker = broker
        self.version: str | None = None

    def is_available(self) -> bool:
        res = _run(self.broker, [self.bandit_bin, "--version"], Path("."), 10)
        if res.exit_code != 0:
            return False
        self.version = (res.stdout or res.stderr).strip()
        return True

    def run(self, repo_path: str, timeout: int = 300) -> ScannerResult:
        if not self.is_available():
            return ScannerResult(scanner_name=self.name, scanner_version=None, status="not_installed", findings=[], error="bandit not installed")
        cwd = Path(repo_path)
        res = _run(self.broker, [self.bandit_bin, "-r", ".", "-f", "json", "-q"], cwd, timeout)
        if res.timed_out:
            return ScannerResult(scanner_name=self.name, scanner_version=self.version, status="timed_out", findings=[], error="timeout", duration_seconds=res.duration_seconds)
        if res.exit_code not in (0, 1):
            return ScannerResult(scanner_name=self.name, scanner_version=self.version, status="failed", findings=[], error=res.stderr.strip() or f"exit {res.exit_code}", duration_seconds=res.duration_seconds)
        findings: list[dict[str, Any]] = []
        try:
            data = json.loads(res.stdout) if res.stdout.strip() else {}
        except json.JSONDecodeError:
            return ScannerResult(scanner_name=self.name, scanner_version=self.version, status="failed", findings=[], error="malformed output", duration_seconds=res.duration_seconds)
        for item in data.get("results", []) or []:
            sev = (item.get("issue_severity") or "MEDIUM").lower()
            severity = {"high": "high", "medium": "medium", "low": "low"}.get(sev, "medium")
            findings.append({
                "category": "security",
                "rule_id": item.get("test_id", "BANDIT"),
                "title": item.get("issue_text", "bandit finding"),
                "description": item.get("issue_text"),
                "severity": severity,
                "confidence": (item.get("issue_confidence") or "medium").lower(),
                "file_path": item.get("filename"),
                "start_line": item.get("line_number"),
                "end_line": item.get("line_number"),
                "evidence": {"bandit": item},
            })
        return ScannerResult(scanner_name=self.name, scanner_version=self.version, status="completed", findings=findings, duration_seconds=res.duration_seconds)


# aliases
BanditScanner = BanditAdapter
