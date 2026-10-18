"""Trivy scanner adapter (fs/container vulnerabilities)."""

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


class TrivyAdapter:
    name = "trivy"

    def __init__(self, trivy_bin: str = "trivy", broker: Any = None):
        self.trivy_bin = trivy_bin
        self.broker = broker
        self.version: str | None = None

    def is_available(self) -> bool:
        res = _run(self.broker, [self.trivy_bin, "--version"], Path("."), 10)
        if res.exit_code != 0 and not (res.stdout or "").strip():
            return False
        self.version = (res.stdout or res.stderr).strip()
        return True

    def run(self, repo_path: str, timeout: int = 300) -> ScannerResult:
        if not self.is_available():
            return ScannerResult(scanner_name=self.name, scanner_version=None, status="not_installed", findings=[], error="trivy not installed")
        cwd = Path(repo_path)
        res = _run(self.broker, [self.trivy_bin, "fs", "--format", "json", "."], cwd, timeout)
        if res.timed_out:
            return ScannerResult(scanner_name=self.name, scanner_version=self.version, status="timed_out", findings=[], error="timeout", duration_seconds=res.duration_seconds)
        if res.exit_code not in (0, 1):
            return ScannerResult(scanner_name=self.name, scanner_version=self.version, status="failed", findings=[], error=res.stderr.strip() or f"exit {res.exit_code}", duration_seconds=res.duration_seconds)
        findings: list[dict[str, Any]] = []
        try:
            data = json.loads(res.stdout) if res.stdout.strip() else {}
        except json.JSONDecodeError:
            return ScannerResult(scanner_name=self.name, scanner_version=self.version, status="failed", findings=[], error="malformed output", duration_seconds=res.duration_seconds)
        for result in (data.get("Results") or []):
            for vuln in (result.get("Vulnerabilities") or []):
                findings.append({
                    "category": "dependency",
                    "rule_id": vuln.get("VulnerabilityID", "TRIVY"),
                    "title": vuln.get("Title", vuln.get("VulnerabilityID", "trivy finding")),
                    "description": vuln.get("Description"),
                    "severity": (vuln.get("Severity") or "medium").lower(),
                    "confidence": "high",
                    "file_path": result.get("Target"),
                    "start_line": None,
                    "end_line": None,
                    "evidence": {"trivy": vuln},
                })
            for mis in (result.get("Misconfigurations") or []):
                findings.append({
                    "category": "iac",
                    "rule_id": mis.get("ID", "TRIVY"),
                    "title": mis.get("Title", "trivy misconfiguration"),
                    "description": mis.get("Description"),
                    "severity": (mis.get("Severity") or "medium").lower(),
                    "confidence": "high",
                    "file_path": result.get("Target"),
                    "start_line": None,
                    "end_line": None,
                    "evidence": {"trivy": mis},
                })
        return ScannerResult(scanner_name=self.name, scanner_version=self.version, status="completed", findings=findings, duration_seconds=res.duration_seconds)


TrivyScanner = TrivyAdapter
