"""Pyright adapter -- Python static type checking (experimental alternative to mypy).

This adapter is **experimental**: registered and runnable when explicitly
enabled, but not part of the validated Phase 2 matrix, so ``spec.supported`` is
``False``. It works offline once Node/``pyright`` is installed.

Output shape parsed (``pyright --outputjson .``)::

    {"version": "1.1.x", "generalDiagnostics": [
        {"file": "src/server.py", "severity": "error"|"warning"|"information",
         "message": "...", "rule": "reportGeneralTypeIssues",
         "range": {"start": {"line": 19, "character": 0},
                   "end": {"line": 19, "character": 12}}}],
     "summary": {...}}

Pyright reports **zero-based** line numbers; the contract (and every other
adapter) is one-based, so ``line + 1`` is applied here.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from autofix_os.scanners.adapter import (
    PARSER_CONTRACT_VERSION,
    ScannerResult,
    ScannerSpec,
    ScannerStatus,
    failure_result,
    first_line,
    normalize_severity,
    to_repo_relative,
)
from autofix_os.scanners.broker import BrokerLike, ExecutionResult, run_via_broker
from autofix_os.scanners.matrix import applicability_reason

SPEC = ScannerSpec(
    scanner_id="pyright",
    display_name="Pyright",
    category="type_error",
    capabilities=("type_checking", "static_analysis"),
    languages=frozenset({"python"}),
    executable="pyright",
    version_args=("--version",),
    requires_network=False,
    severity_map=(("error", "high"), ("warning", "medium"), ("information", "info")),
    supported=False,
    doc_url="https://microsoft.github.io/pyright/",
    notes="Experimental. Pyright line numbers are zero-based and are shifted to one-based here.",
)

#: Pyright severities are not the AutoFix vocabulary; map before normalising.
_SEVERITY_MAP = {"error": "high", "warning": "medium", "information": "info"}


def _run(broker: BrokerLike, command: list[str], cwd: Path, timeout: int) -> ExecutionResult:
    """Dispatch *command* through the injected broker, else the default runner."""
    return run_via_broker(broker, command, cwd, timeout)


def _as_dict(value: Any) -> dict[str, Any]:
    """Narrow a decoded JSON value to a mapping, or an empty mapping."""
    if isinstance(value, dict):
        return {str(key): item for key, item in value.items()}
    return {}


def _one_based(line: Any) -> int | None:
    """Pyright line numbers are zero-based; the contract is one-based."""
    if not isinstance(line, int):
        return None
    return line + 1


class PyrightAdapter:
    name = SPEC.scanner_id
    spec = SPEC

    def __init__(self, pyright_bin: str = "pyright", broker: BrokerLike = None) -> None:
        self.pyright_bin = pyright_bin
        self.broker = broker
        self.version: str | None = None

    def is_available(self) -> bool:
        res = _run(self.broker, [self.pyright_bin, *SPEC.version_args], Path("."), 60)
        # pyright exits 1 when the checked project has type errors, so a
        # non-zero exit with a version banner is still "installed".
        text = (res.stdout or res.stderr).strip()
        if res.exit_code != 0 and not text:
            return False
        self.version = text or None
        return True

    def version_command(self) -> list[str]:
        return [self.pyright_bin, *SPEC.version_args]

    def scan_command(self) -> list[str]:
        return [self.pyright_bin, "--outputjson", "."]

    def parse_output(self, stdout: str, repo_path: str) -> list[dict[str, Any]]:
        """Parse a pyright JSON report into normalized finding dicts."""
        text = (stdout or "").strip()
        if not text:
            return []
        data = json.loads(text)
        if not isinstance(data, dict):
            raise ValueError("unexpected pyright output shape (expected a JSON object)")
        findings: list[dict[str, Any]] = []
        for diagnostic in data.get("generalDiagnostics") or []:
            if not isinstance(diagnostic, dict):
                continue
            rule_id = str(diagnostic.get("rule") or "PYRIGHT")
            message = str(diagnostic.get("message") or rule_id)
            relative = to_repo_relative(diagnostic.get("file"), repo_path)
            rng: dict[str, Any] = _as_dict(diagnostic.get("range"))
            start: dict[str, Any] = _as_dict(rng.get("start"))
            end: dict[str, Any] = _as_dict(rng.get("end"))
            reported = str(diagnostic.get("severity") or "error").lower()
            start_line = _one_based(start.get("line"))
            end_line = _one_based(end.get("line")) or start_line
            findings.append(
                {
                    "category": "type_error",
                    "rule_id": rule_id,
                    "title": message[:400],
                    "description": f"{message} (pyright {rule_id})"[:2000],
                    "severity": normalize_severity(_SEVERITY_MAP.get(reported), default="medium"),
                    "confidence": "high",
                    "file_path": relative,
                    "start_line": start_line,
                    "end_line": end_line,
                    "start_column": start.get("character"),
                    "end_column": end.get("character"),
                    "symbol": rule_id,
                    "remediation": None,
                    "evidence": {
                        "locator": {"path": relative, "line": start_line},
                        "severity_basis": "pyright-severity",
                        "reported_severity": diagnostic.get("severity"),
                        "raw": diagnostic,
                    },
                }
            )
        return findings

    def run(
        self,
        repo_path: str,
        timeout: int = 300,
        *,
        languages: Mapping[str, Any] | None = None,
    ) -> ScannerResult:
        command = self.scan_command()
        reason = applicability_reason(SPEC, repo_path, languages)
        if reason is not None:
            return failure_result(
                self.name, status=ScannerStatus.UNSUPPORTED, error=reason, reason=reason, command=command
            )
        if not self.is_available():
            msg = f"{self.name} executable not found"
            return failure_result(
                self.name, status=ScannerStatus.NOT_INSTALLED, error=msg, reason=msg, command=command
            )

        cwd = Path(repo_path)
        res = _run(self.broker, command, cwd, timeout)
        common: dict[str, Any] = {
            "version": self.version,
            "duration_seconds": res.duration_seconds,
            "exit_code": res.exit_code,
            "command": command,
            "raw_stdout": res.stdout or "",
            "raw_stderr": res.stderr or "",
        }
        if res.timed_out:
            return failure_result(
                self.name,
                status=ScannerStatus.TIMED_OUT,
                error=f"pyright exceeded the {timeout}s budget",
                reason="timeout",
                **common,
            )
        # pyright documents exit 0 = no errors, 1 = errors found, >=2 = fatal.
        if res.exit_code not in (0, 1):
            return failure_result(
                self.name,
                status=ScannerStatus.FAILED,
                error=first_line(res.stderr) or f"pyright exited with code {res.exit_code}",
                reason="nonzero-exit",
                **common,
            )
        try:
            findings = self.parse_output(res.stdout or "", repo_path)
        except (json.JSONDecodeError, ValueError) as exc:
            return failure_result(
                self.name,
                status=ScannerStatus.FAILED,
                error=f"unparsable pyright JSON output: {exc}",
                reason="malformed-output",
                **common,
            )
        return ScannerResult(
            scanner_name=self.name,
            scanner_version=self.version,
            status=ScannerStatus.COMPLETED.value,
            findings=findings,
            duration_seconds=res.duration_seconds,
            exit_code=res.exit_code,
            command=command,
            raw_stdout=res.stdout or "",
            raw_stderr=res.stderr or "",
            parser_version=PARSER_CONTRACT_VERSION,
            capabilities=SPEC.capabilities,
        )


PyrightScanner = PyrightAdapter
