"""Checkov scanner adapter (IaC)."""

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


class CheckovAdapter:
    name = "checkov"

    def __init__(self, checkov_bin: str = "checkov", broker: Any = None):
        self.checkov_bin = checkov_bin
        self.broker = broker
        self.version: str | None = None

    def is_available(self) -> bool:
        res = _run(self.broker, [self.checkov_bin, "--version"], Path("."), 10)
        if res.exit_code not in (0, 1) and not (res.stdout or "").strip():
            return False
        self.version = (res.stdout or res.stderr).strip()
        return True

    def run(self, repo_path: str, timeout: int = 300) -> ScannerResult:
        if not self.is_available():
            return ScannerResult(scanner_name=self.name, scanner_version=None, status="not_installed", findings=[], error="checkov not installed")
        cwd = Path(repo_path)
        res = _run(self.broker, [self.checkov_bin, "-d", ".", "-o", "json", "--quiet"], cwd, timeout)
        if res.timed_out:
            return ScannerResult(scanner_name=self.name, scanner_version=self.version, status="timed_out", findings=[], error="timeout", duration_seconds=res.duration_seconds)
        if res.exit_code not in (0, 1):
            return ScannerResult(scanner_name=self.name, scanner_version=self.version, status="failed", findings=[], error=res.stderr.strip() or f"exit {res.exit_code}", duration_seconds=res.duration_seconds)
        findings: list[dict[str, Any]] = []
        try:
            data = json.loads(res.stdout) if res.stdout.strip() else {}
        except json.JSONDecodeError:
            return ScannerResult(scanner_name=self.name, scanner_version=self.version, status="failed", findings=[], error="malformed output", duration_seconds=res.duration_seconds)
        # checkov may return list (one per framework) or dict
        results_list = data if isinstance(data, list) else [data]
        for block in results_list:
            failed = (block.get("results", {}) or {}).get("failed_checks", []) if isinstance(block, dict) else []
            for item in failed or []:
                rng = item.get("file_line_range") or [None, None]
                findings.append({
                    "category": "iac",
                    "rule_id": item.get("check_id", "CHECKOV"),
                    "title": item.get("check_name", "checkov finding"),
                    "description": item.get("check_name"),
                    "severity": "medium",
                    "confidence": "high",
                    "file_path": item.get("file_path"),
                    "start_line": rng[0] if isinstance(rng, list) and rng else None,
                    "end_line": rng[1] if isinstance(rng, list) and len(rng) > 1 else None,
                    "evidence": {"checkov": item},
                })
        return ScannerResult(scanner_name=self.name, scanner_version=self.version, status="completed", findings=findings, duration_seconds=res.duration_seconds)


CheckovScanner = CheckovAdapter
