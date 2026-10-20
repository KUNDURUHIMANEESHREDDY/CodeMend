"""Ruff adapter -- real lint / code-quality static analysis (Phase 2 matrix).

Verified against ``ruff 0.17.0``:

* ``ruff check --output-format json --no-cache .``
* exit ``0`` = clean, ``1`` = findings, ``2`` = usage/config error
* JSON is a **list** of diagnostics with ``code``, ``name``, ``message``,
  ``severity``, ``location{row,column}``, ``end_location`` and absolute
  ``filename`` values (relativised here for stable fingerprints).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from autofix_os.scanners.adapter import (
    PARSER_CONTRACT_VERSION,
    TRUNCATED_OUTPUT_REASON,
    ScannerResult,
    ScannerSpec,
    ScannerStatus,
    failure_result,
    first_line,
    to_repo_relative,
    truncated_output_error,
)
from autofix_os.scanners.broker import BrokerLike, ExecutionResult, run_via_broker
from autofix_os.scanners.matrix import applicability_reason

SPEC = ScannerSpec(
    scanner_id="ruff",
    display_name="Ruff",
    category="lint",
    capabilities=("static_analysis", "lint", "code_quality"),
    languages=frozenset({"python"}),
    executable="ruff",
    version_args=("--version",),
    requires_network=False,
    severity_map=(("error", "medium"), ("warning", "low"), ("info", "info"), ("default", "medium")),
    doc_url="https://docs.astral.sh/ruff/",
    notes="Ruff severity is a diagnostic class, not risk; it maps to medium/low/info.",
)


def _run(
    broker: BrokerLike,
    command: list[str],
    cwd: Path,
    timeout: int,
    max_output_bytes: int | None = None,
) -> ExecutionResult:
    """Dispatch *command* through the injected broker, else the default runner."""
    return run_via_broker(
        broker, command, cwd, timeout, max_output_bytes=max_output_bytes
    )


def category_for_code(code: str) -> str:
    """Map a Ruff rule code to an AutoFix category."""
    if code.startswith("S"):  # flake8-bandit rules
        return "security"
    if code.startswith("D"):  # pydocstyle
        return "code_quality"
    return "lint"


#: Ruff's ``severity`` field is a diagnostic class (error/warning/info), not a
#: risk level. It is mapped per category and the mapping is recorded in the
#: evidence as ``severity_basis`` so no result is silently downgraded.
_RUFF_LINT_SEVERITY = {"error": "medium", "warning": "low", "info": "info"}
_RUFF_SECURITY_SEVERITY = {"error": "high", "warning": "medium", "info": "low"}


def severity_for(category: str, reported: object) -> tuple[str, str]:
    """Return ``(severity, severity_basis)`` for a Ruff diagnostic."""
    key = str(reported or "").strip().lower()
    if category == "security":
        return _RUFF_SECURITY_SEVERITY.get(key, "medium"), "ruff-severity:security"
    return _RUFF_LINT_SEVERITY.get(key, "medium"), "ruff-severity:lint"


class RuffAdapter:
    name = SPEC.scanner_id
    spec = SPEC

    def __init__(
        self,
        ruff_bin: str = "ruff",
        broker: BrokerLike = None,
        max_output_bytes: int | None = None,
    ):
        self.ruff_bin = ruff_bin
        self.broker = broker
        #: The cap the runner applies to this tool's output: the declared
        #: (configured) one, never a smaller hard-coded default.
        self.max_output_bytes = int(max_output_bytes or SPEC.max_output_bytes)
        self.version: str | None = None

    def is_available(self) -> bool:
        res = _run(
            self.broker,
            [self.ruff_bin, "--version"],
            cwd=Path("."),
            timeout=30,
            max_output_bytes=self.max_output_bytes,
        )
        if res.exit_code != 0:
            return False
        self.version = (res.stdout or res.stderr).strip() or None
        return True

    def version_command(self) -> list[str]:
        return [self.ruff_bin, *SPEC.version_args]

    def scan_command(self) -> list[str]:
        return [self.ruff_bin, "check", "--output-format", "json", "--no-cache", "."]

    def run(
        self,
        repo_path: str,
        timeout: int = 300,
        *,
        languages: dict[str, float] | None = None,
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
        res = _run(self.broker, command, cwd, timeout, self.max_output_bytes)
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
                error=f"ruff exceeded the {timeout}s budget",
                reason="timeout",
                **common,
            )
        if res.exit_code not in (0, 1):
            return failure_result(
                self.name,
                status=ScannerStatus.FAILED,
                error=first_line(res.stderr) or f"ruff exited with code {res.exit_code}",
                reason="nonzero-exit",
                **common,
            )

        text = (res.stdout or "").strip()
        if not text:
            return ScannerResult(
                scanner_name=self.name,
                scanner_version=self.version,
                status=ScannerStatus.COMPLETED.value,
                findings=[],
                duration_seconds=res.duration_seconds,
                exit_code=res.exit_code,
                command=command,
                raw_stdout=res.stdout or "",
                raw_stderr=res.stderr or "",
            )
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            if res.truncated:
                # The report was cut by the output cap, not broken by the
                # tool: calling that "malformed" would blame the tool for
                # our own limit.
                return failure_result(
                    self.name,
                    status=ScannerStatus.FAILED,
                    error=truncated_output_error(self.max_output_bytes),
                    reason=TRUNCATED_OUTPUT_REASON,
                    **common,
                )
            return failure_result(
                self.name,
                status=ScannerStatus.FAILED,
                error=f"unparsable ruff JSON output: {exc}",
                reason="malformed-output",
                **common,
            )
        if not isinstance(data, list):
            return failure_result(
                self.name,
                status=ScannerStatus.FAILED,
                error="unexpected ruff output shape (expected a JSON array)",
                reason="malformed-output",
                **common,
            )

        findings: list[dict[str, Any]] = []
        for item in data:
            if not isinstance(item, dict):
                continue
            code = str(item.get("code") or "RUFF")
            message = str(item.get("message") or code)
            location = item.get("location") or {}
            end_location = item.get("end_location") or {}
            relative = to_repo_relative(item.get("filename"), repo_path)
            fix = item.get("fix") if isinstance(item.get("fix"), dict) else None
            category = category_for_code(code)
            severity, severity_basis = severity_for(category, item.get("severity"))
            findings.append(
                {
                    "category": category,
                    "rule_id": code,
                    "title": message[:400],
                    "description": f"{message} ({code})"[:2000],
                    "severity": severity,
                    "confidence": "high",
                    "file_path": relative,
                    "start_line": location.get("row"),
                    "end_line": end_location.get("row") or location.get("row"),
                    "start_column": location.get("column"),
                    "end_column": end_location.get("column"),
                    "symbol": item.get("name"),
                    "remediation": fix.get("message") if fix else None,
                    "evidence": {
                        "locator": {"path": relative, "line": location.get("row")},
                        "severity_basis": severity_basis,
                        "reported_severity": item.get("severity"),
                        "raw": item,
                    },
                }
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


RuffScanner = RuffAdapter
