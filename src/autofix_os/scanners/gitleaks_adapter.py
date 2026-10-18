"""Gitleaks scanner adapter (secrets)."""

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


class GitleaksAdapter:
    name = "gitleaks"

    def __init__(self, gitleaks_bin: str = "gitleaks", broker: Any = None):
        self.gitleaks_bin = gitleaks_bin
        self.broker = broker
        self.version: str | None = None

    def is_available(self) -> bool:
        res = _run(self.broker, [self.gitleaks_bin, "version"], Path("."), 10)
        if res.exit_code != 0 and not (res.stdout or "").strip():
            return False
        self.version = (res.stdout or res.stderr).strip()
        return True

    def run(self, repo_path: str, timeout: int = 300) -> ScannerResult:
        if not self.is_available():
            return ScannerResult(scanner_name=self.name, scanner_version=None, status="not_installed", findings=[], error="gitleaks not installed")
        cwd = Path(repo_path)
        # Try writing report to a temp file path inside repo? Use stdout via --report-path /dev/stdout if supported.
        res = _run(self.broker, [self.gitleaks_bin, "detect", "--source", ".", "--report-format", "json", "--report-path", "-", "--no-banner"], cwd, timeout)
        if res.timed_out:
            return ScannerResult(scanner_name=self.name, scanner_version=self.version, status="timed_out", findings=[], error="timeout", duration_seconds=res.duration_seconds)
        if res.exit_code not in (0, 1):
            return ScannerResult(scanner_name=self.name, scanner_version=self.version, status="failed", findings=[], error=res.stderr.strip() or f"exit {res.exit_code}", duration_seconds=res.duration_seconds)
        findings: list[dict[str, Any]] = []
        text = (res.stdout or "").strip()
        # If stdout empty, maybe report went to file; nothing to parse
        try:
            data = json.loads(text) if text else []
        except json.JSONDecodeError:
            return ScannerResult(scanner_name=self.name, scanner_version=self.version, status="failed", findings=[], error="malformed output", duration_seconds=res.duration_seconds)
        if isinstance(data, dict):
            data = data.get("findings", []) or []
        for item in data or []:
            findings.append({
                "category": "secret",
                "rule_id": item.get("RuleID", "GITLEAKS"),
                "title": item.get("Description", "potential secret"),
                "description": item.get("Description"),
                "severity": "high",
                "confidence": "high",
                "file_path": item.get("File"),
                "start_line": item.get("StartLine"),
                "end_line": item.get("EndLine"),
                "evidence": {"gitleaks": item},
            })
        return ScannerResult(scanner_name=self.name, scanner_version=self.version, status="completed", findings=findings, duration_seconds=res.duration_seconds)


GitleaksScanner = GitleaksAdapter
