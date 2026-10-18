"""Pyright scanner adapter (Python type checking)."""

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


class PyrightAdapter:
    name = "pyright"

    def __init__(self, pyright_bin: str = "pyright", broker: Any = None):
        self.pyright_bin = pyright_bin
        self.broker = broker
        self.version: str | None = None

    def is_available(self) -> bool:
        res = _run(self.broker, [self.pyright_bin, "--version"], Path("."), 10)
        if res.exit_code not in (0, 1):
            return False
        self.version = (res.stdout or res.stderr).strip()
        return True

    def run(self, repo_path: str, timeout: int = 300) -> ScannerResult:
        if not self.is_available():
            return ScannerResult(scanner_name=self.name, scanner_version=None, status="not_installed", findings=[], error="pyright not installed")
        cwd = Path(repo_path)
        res = _run(self.broker, [self.pyright_bin, "--outputjson", "."], cwd, timeout)
        if res.timed_out:
            return ScannerResult(scanner_name=self.name, scanner_version=self.version, status="timed_out", findings=[], error="timeout", duration_seconds=res.duration_seconds)
        findings: list[dict[str, Any]] = []
        try:
            data = json.loads(res.stdout) if res.stdout.strip() else {}
        except json.JSONDecodeError:
            # pyright may print diagnostics to stderr; treat as failed only if no stdout
            if res.exit_code not in (0, 1):
                return ScannerResult(scanner_name=self.name, scanner_version=self.version, status="failed", findings=[], error=res.stderr.strip() or "malformed output", duration_seconds=res.duration_seconds)
            data = {}
        for d in data.get("generalDiagnostics", []) or []:
            sev = d.get("severity", "error")
            findings.append({
                "category": "type_error",
                "rule_id": d.get("rule", "PYRIGHT"),
                "title": d.get("message", "pyright finding"),
                "description": d.get("message"),
                "severity": "high" if sev == "error" else "medium",
                "confidence": "high",
                "file_path": d.get("file"),
                "start_line": (d.get("range", {}).get("start", {}).get("line", 0) + 1) if d.get("range") else None,
                "end_line": (d.get("range", {}).get("end", {}).get("line", 0) + 1) if d.get("range") else None,
                "evidence": {"pyright": d},
            })
        status = "completed" if res.exit_code in (0, 1, 2) else "failed"
        if status == "failed":
            return ScannerResult(scanner_name=self.name, scanner_version=self.version, status="failed", findings=[], error=res.stderr.strip() or f"exit {res.exit_code}", duration_seconds=res.duration_seconds)
        return ScannerResult(scanner_name=self.name, scanner_version=self.version, status="completed", findings=findings, duration_seconds=res.duration_seconds)


PyrightScanner = PyrightAdapter
