"""ESLint adapter -- JavaScript lint (experimental).

This adapter is **experimental**: registered and runnable when explicitly
enabled, but not part of the validated Phase 2 matrix, so ``spec.supported`` is
``False``.

Safety: ESLint configuration is executable JavaScript. This adapter never
loads configuration from the scanned repository -- it always passes
``--no-config-lookup`` with a fixed built-in rule set, so an untrusted
repository cannot execute code through an ``eslint.config.js``. Only
JavaScript files are linted; TypeScript is covered by the ``tsc`` adapter.

Output shape parsed (``eslint --no-config-lookup --format json .``)::

    [{"filePath": "...", "messages": [
        {"ruleId": "no-eval", "severity": 2, "message": "...",
         "line": 2, "column": 33, "endLine": 2, "endColumn": 37}],
      "errorCount": 1, "warningCount": 0}]

Exit codes: ``0`` clean, ``1`` lint findings, ``2`` config/fatal error.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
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

#: Fixed built-in rule set. Kept narrow and security/bug oriented; repository
#: ESLint config is deliberately never loaded (see module docstring).
BUILTIN_RULES: dict[str, str] = {
    "no-eval": "error",
    "no-implied-eval": "error",
    "no-new-func": "error",
    "no-unused-vars": "warn",
}

SPEC = ScannerSpec(
    scanner_id="eslint",
    display_name="ESLint",
    category="lint",
    capabilities=("static_analysis", "lint"),
    languages=frozenset({"javascript"}),
    executable="eslint",
    version_args=("--version",),
    requires_network=False,
    severity_map=(("error", "medium"), ("warning", "low"), ("default", "low")),
    supported=False,
    doc_url="https://eslint.org/",
    notes=(
        "Experimental. Runs with --no-config-lookup and a fixed built-in rule "
        "set so repository-provided ESLint config is never loaded; JavaScript only."
    ),
)

_SEVERITY_MAP = {2: "medium", 1: "low"}


def _run(
    broker: BrokerLike,
    command: list[str],
    cwd: Path,
    timeout: int,
    max_output_bytes: int | None = None,
) -> ExecutionResult:
    return run_via_broker(broker, command, cwd, timeout, max_output_bytes=max_output_bytes)


class EslintAdapter:
    name = SPEC.scanner_id
    spec = SPEC

    def __init__(
        self,
        eslint_bin: str = "eslint",
        broker: BrokerLike = None,
        max_output_bytes: int | None = None,
    ) -> None:
        self.eslint_bin = eslint_bin
        self.broker = broker
        self.max_output_bytes = int(max_output_bytes or SPEC.max_output_bytes)
        self.version: str | None = None

    def is_available(self) -> bool:
        res = _run(
            self.broker,
            [self.eslint_bin, *SPEC.version_args],
            Path("."),
            30,
            self.max_output_bytes,
        )
        if res.exit_code != 0:
            return False
        self.version = (res.stdout or res.stderr).strip() or None
        return True

    def version_command(self) -> list[str]:
        return [self.eslint_bin, *SPEC.version_args]

    def scan_command(self) -> list[str]:
        return [
            self.eslint_bin,
            "--no-config-lookup",
            "--format",
            "json",
            "--rule",
            json.dumps(BUILTIN_RULES, separators=(",", ":"), sort_keys=True),
            ".",
        ]

    def parse_output(self, stdout: str, repo_path: str) -> list[dict[str, Any]]:
        text = (stdout or "").strip()
        if not text:
            return []
        data = json.loads(text)
        if not isinstance(data, list):
            raise ValueError("unexpected eslint output shape (expected a JSON array)")
        findings: list[dict[str, Any]] = []
        for entry in data:
            if not isinstance(entry, dict):
                continue
            relative = to_repo_relative(entry.get("filePath"), repo_path)
            messages = entry.get("messages")
            if not isinstance(messages, list):
                continue
            for message in messages:
                if not isinstance(message, dict):
                    continue
                rule_id = str(message.get("ruleId") or "eslint")
                text_message = str(message.get("message") or rule_id)
                severity_code = message.get("severity")
                severity = _SEVERITY_MAP.get(severity_code, "low") if isinstance(severity_code, int) else "low"
                line = message.get("line")
                end_line = message.get("endLine") or line
                findings.append(
                    {
                        "category": "lint",
                        "rule_id": rule_id,
                        "title": text_message[:400],
                        "description": f"{text_message} (eslint {rule_id})"[:2000],
                        "severity": severity,
                        "confidence": "high",
                        "file_path": relative,
                        "start_line": line,
                        "end_line": end_line,
                        "start_column": message.get("column"),
                        "end_column": message.get("endColumn"),
                        "symbol": rule_id,
                        "remediation": None,
                        "evidence": {
                            "locator": {"path": relative, "line": line},
                            "severity_basis": "eslint-severity",
                            "reported_severity": severity_code,
                            "raw": message,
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
                error=f"{self.name} exceeded the {timeout}s budget",
                reason="timeout",
                **common,
            )
        combined = f"{res.stdout or ''}\n{res.stderr or ''}"
        if res.exit_code == 2 and "all of the files matching the glob pattern" in combined:
            # No JavaScript files to lint (for example a TypeScript-only
            # project): a reported gap, never a clean result.
            msg = "no javascript files to lint"
            return failure_result(
                self.name,
                status=ScannerStatus.UNSUPPORTED,
                error=msg,
                reason="unsupported: no javascript files detected",
                **common,
            )
        if res.exit_code not in (0, 1):
            return failure_result(
                self.name,
                status=ScannerStatus.FAILED,
                error=first_line(res.stderr) or f"eslint exited with code {res.exit_code}",
                reason="nonzero-exit",
                **common,
            )
        try:
            findings = self.parse_output(res.stdout or "", repo_path)
        except (json.JSONDecodeError, ValueError) as exc:
            if res.truncated:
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
                error=f"unparsable eslint JSON output: {exc}",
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


EslintScanner = EslintAdapter
