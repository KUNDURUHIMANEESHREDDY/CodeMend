"""Mypy scanner adapter (Python type checking)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from autofix_os.scanners.adapter import ScannerResult
from autofix_os.scanners.broker import run_command as _default_run

_LINE_RE = re.compile(r"^(?P<file>.+?):(?P<line>\d+)(?::\d+)?:\s*(?P<sev>error|warning|note):\s*(?P<msg>.+?)(?:\s+\[(?P<code>[^\]]+)\])?\s*$")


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


class MypyAdapter:
    name = "mypy"

    def __init__(self, mypy_bin: str = "mypy", broker: Any = None):
        self.mypy_bin = mypy_bin
        self.broker = broker
        self.version: str | None = None

    def is_available(self) -> bool:
        res = _run(self.broker, [self.mypy_bin, "--version"], Path("."), 10)
        if res.exit_code != 0:
            return False
        self.version = (res.stdout or res.stderr).strip()
        return True

    def run(self, repo_path: str, timeout: int = 300) -> ScannerResult:
        if not self.is_available():
            return ScannerResult(scanner_name=self.name, scanner_version=None, status="not_installed", findings=[], error="mypy not installed")
        cwd = Path(repo_path)
        res = _run(self.broker, [self.mypy_bin, ".", "--no-color-output"], cwd, timeout)
        if res.timed_out:
            return ScannerResult(scanner_name=self.name, scanner_version=self.version, status="timed_out", findings=[], error="timeout", duration_seconds=res.duration_seconds)
        # mypy exits 1 when errors found
        if res.exit_code not in (0, 1):
            return ScannerResult(scanner_name=self.name, scanner_version=self.version, status="failed", findings=[], error=res.stderr.strip() or f"exit {res.exit_code}", duration_seconds=res.duration_seconds)
        findings: list[dict[str, Any]] = []
        for line in (res.stdout or "").splitlines():
            m = _LINE_RE.match(line.strip())
            if not m:
                continue
            if m.group("sev") not in ("error", "warning"):
                continue
            findings.append({
                "category": "type_error",
                "rule_id": m.group("code") or "MYPY",
                "title": m.group("msg"),
                "description": m.group("msg"),
                "severity": "high" if m.group("sev") == "error" else "medium",
                "confidence": "high",
                "file_path": m.group("file"),
                "start_line": int(m.group("line")),
                "end_line": int(m.group("line")),
                "evidence": {"mypy": line},
            })
        return ScannerResult(scanner_name=self.name, scanner_version=self.version, status="completed", findings=findings, duration_seconds=res.duration_seconds)


MypyScanner = MypyAdapter
PyrightAdapter = None  # placeholder replaced below? no
