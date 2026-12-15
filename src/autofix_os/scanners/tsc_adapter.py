"""TypeScript compiler adapter -- type checking (experimental).

This adapter is **experimental**: registered and runnable when explicitly
enabled, but not part of the validated Phase 2 matrix, so ``spec.supported`` is
``False``. It requires a ``tsconfig.json`` manifest and reports ``unsupported``
when one is absent, rather than inventing compiler flags that guess a project
layout.

Command: ``tsc --noEmit --pretty false --project .``

Output shape parsed (one diagnostic per line)::

    app.ts(2,35): error TS2345: Argument of type 'string' is not assignable ...

``tsc`` 5.9 exits ``2`` when the project has type errors; exit codes ``0``,
``1`` and ``2`` are accepted, and a non-zero exit without a single parsed
diagnostic is a failure -- never a clean result.
"""

from __future__ import annotations

import re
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
    to_repo_relative,
)
from autofix_os.scanners.broker import BrokerLike, ExecutionResult, run_via_broker
from autofix_os.scanners.matrix import applicability_reason

SPEC = ScannerSpec(
    scanner_id="tsc",
    display_name="TypeScript (tsc)",
    category="type_error",
    capabilities=("type_checking", "static_analysis"),
    languages=frozenset({"typescript"}),
    executable="tsc",
    version_args=("--version",),
    requires_network=False,
    requires_files=("tsconfig.json",),
    severity_map=(("error", "high"), ("default", "high")),
    supported=False,
    doc_url="https://www.typescriptlang.org/",
    notes="Experimental. Needs tsconfig.json; parses pretty=false TSxxxx diagnostic lines.",
)

_DIAGNOSTIC = re.compile(
    r"^(?P<file>.+?)\((?P<line>\d+),(?P<column>\d+)\):\s+"
    r"(?P<level>error|warning)\s+(?P<code>TS\d+):\s+(?P<message>.*)$"
)


def _run(
    broker: BrokerLike,
    command: list[str],
    cwd: Path,
    timeout: int,
) -> ExecutionResult:
    return run_via_broker(broker, command, cwd, timeout)


class TscAdapter:
    name = SPEC.scanner_id
    spec = SPEC

    def __init__(self, tsc_bin: str = "tsc", broker: BrokerLike = None) -> None:
        self.tsc_bin = tsc_bin
        self.broker = broker
        self.version: str | None = None

    def is_available(self) -> bool:
        res = _run(self.broker, [self.tsc_bin, *SPEC.version_args], Path("."), 30)
        if res.exit_code != 0:
            return False
        self.version = (res.stdout or res.stderr).strip() or None
        return True

    def version_command(self) -> list[str]:
        return [self.tsc_bin, *SPEC.version_args]

    def scan_command(self) -> list[str]:
        return [self.tsc_bin, "--noEmit", "--pretty", "false", "--project", "."]

    def parse_output(self, stdout: str, repo_path: str) -> list[dict[str, Any]]:
        findings: list[dict[str, Any]] = []
        for raw_line in (stdout or "").splitlines():
            match = _DIAGNOSTIC.match(raw_line.strip())
            if match is None:
                continue
            rule_id = match.group("code")
            message = match.group("message")
            relative = to_repo_relative(match.group("file"), repo_path)
            line = int(match.group("line"))
            findings.append(
                {
                    "category": "type_error",
                    "rule_id": rule_id,
                    "title": message[:400],
                    "description": f"{message} ({rule_id})"[:2000],
                    "severity": "high" if match.group("level") == "error" else "medium",
                    "confidence": "high",
                    "file_path": relative,
                    "start_line": line,
                    "end_line": line,
                    "start_column": int(match.group("column")),
                    "end_column": None,
                    "symbol": rule_id,
                    "remediation": None,
                    "evidence": {
                        "locator": {"path": relative, "line": line},
                        "severity_basis": "tsc-diagnostic",
                        "reported_severity": match.group("level"),
                        "raw": raw_line,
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
                error=f"{self.name} exceeded the {timeout}s budget",
                reason="timeout",
                **common,
            )
        if res.exit_code not in (0, 1, 2):
            return failure_result(
                self.name,
                status=ScannerStatus.FAILED,
                error=first_line(res.stderr) or f"tsc exited with code {res.exit_code}",
                reason="nonzero-exit",
                **common,
            )
        findings = self.parse_output(res.stdout or "", repo_path)
        if res.exit_code != 0 and not findings:
            return failure_result(
                self.name,
                status=ScannerStatus.FAILED,
                error=first_line(res.stdout) or first_line(res.stderr) or "tsc failed without diagnostics",
                reason="nonzero-exit",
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


TscScanner = TscAdapter
