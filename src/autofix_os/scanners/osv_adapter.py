"""OSV-Scanner adapter (dependency vulnerabilities)."""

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


class OSVScannerAdapter:
    name = "osv-scanner"

    def __init__(self, osv_bin: str = "osv-scanner", broker: Any = None):
        self.osv_bin = osv_bin
        self.broker = broker
        self.version: str | None = None

    def is_available(self) -> bool:
        res = _run(self.broker, [self.osv_bin, "--version"], Path("."), 10)
        if res.exit_code not in (0, 1):
            return False
        self.version = (res.stdout or res.stderr).strip()
        return True

    def run(self, repo_path: str, timeout: int = 300) -> ScannerResult:
        if not self.is_available():
            return ScannerResult(scanner_name=self.name, scanner_version=None, status="not_installed", findings=[], error="osv-scanner not installed")
        cwd = Path(repo_path)
        res = _run(self.broker, [self.osv_bin, "scan", "--json", "."], cwd, timeout)
        if res.timed_out:
            return ScannerResult(scanner_name=self.name, scanner_version=self.version, status="timed_out", findings=[], error="timeout", duration_seconds=res.duration_seconds)
        if res.exit_code not in (0, 1):
            return ScannerResult(scanner_name=self.name, scanner_version=self.version, status="failed", findings=[], error=res.stderr.strip() or f"exit {res.exit_code}", duration_seconds=res.duration_seconds)
        findings: list[dict[str, Any]] = []
        try:
            data = json.loads(res.stdout) if res.stdout.strip() else {}
        except json.JSONDecodeError:
            return ScannerResult(scanner_name=self.name, scanner_version=self.version, status="failed", findings=[], error="malformed output", duration_seconds=res.duration_seconds)
        # shape 1: results[].packages[].vulnerabilities[]
        for result in (data.get("results") or []):
            for pkg in (result.get("packages") or []):
                pkginfo = pkg.get("package", {}) or {}
                for vuln in (pkg.get("vulnerabilities") or []):
                    findings.append({
                        "category": "dependency",
                        "rule_id": vuln.get("id", "OSV"),
                        "title": vuln.get("summary", vuln.get("id", "osv finding")),
                        "description": vuln.get("details") or vuln.get("summary"),
                        "severity": "high",
                        "confidence": "high",
                        "file_path": result.get("source", {}).get("path") if isinstance(result.get("source"), dict) else None,
                        "start_line": None,
                        "end_line": None,
                        "evidence": {"osv": {"package": pkginfo, "vulnerability": vuln}},
                    })
        # shape 2: vulnerabilities[]
        for vuln in (data.get("vulnerabilities") or []):
            findings.append({
                "category": "dependency",
                "rule_id": vuln.get("id", "OSV"),
                "title": vuln.get("summary", vuln.get("id", "osv finding")),
                "description": vuln.get("details") or vuln.get("summary"),
                "severity": "high",
                "confidence": "high",
                "file_path": None,
                "start_line": None,
                "end_line": None,
                "evidence": {"osv": vuln},
            })
        return ScannerResult(scanner_name=self.name, scanner_version=self.version, status="completed", findings=findings, duration_seconds=res.duration_seconds)


OsvScannerAdapter = OSVScannerAdapter
OsvAdapter = OSVScannerAdapter
OSVAdapter = OSVScannerAdapter
