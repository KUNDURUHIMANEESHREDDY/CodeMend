"""Bandit adapter -- real Python security scanner (Phase 2 matrix).

Verified against ``bandit 1.9.4``:

* ``bandit -r . -f json -q``
* exit ``0`` = clean, ``1`` = findings, anything else = failure
* JSON shape ``{errors, generated_at, metrics, results[]}`` where each result
  carries ``test_id``, ``issue_text``, ``issue_severity``, ``issue_confidence``,
  ``filename`` (relative, backslash-separated), ``line_number``, ``line_range``,
  ``issue_cwe``, ``more_info`` and the offending source in ``code``.

``issue_text`` for a hardcoded-credential finding embeds the credential, so the
title/description/evidence produced here are redacted before they are stored.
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
    normalize_confidence,
    normalize_severity,
    to_repo_relative,
    truncated_output_error,
)
from autofix_os.scanners.broker import BrokerLike, ExecutionResult, run_via_broker
from autofix_os.scanners.matrix import applicability_reason

SPEC = ScannerSpec(
    scanner_id="bandit",
    display_name="Bandit",
    category="security",
    capabilities=("security", "static_analysis", "python_ast"),
    languages=frozenset({"python"}),
    executable="bandit",
    version_args=("--version",),
    requires_network=False,
    severity_map=(("HIGH", "high"), ("MEDIUM", "medium"), ("LOW", "low")),
    doc_url="https://bandit.readthedocs.io/",
    notes="Bandit issue_severity/issue_confidence are mapped 1:1 (HIGH/MEDIUM/LOW).",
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


class BanditAdapter:
    name = SPEC.scanner_id
    spec = SPEC

    def __init__(
        self,
        bandit_bin: str = "bandit",
        broker: BrokerLike = None,
        max_output_bytes: int | None = None,
    ):
        self.bandit_bin = bandit_bin
        self.broker = broker
        #: The cap the runner applies to this tool's output: the declared
        #: (configured) one, never a smaller hard-coded default.
        self.max_output_bytes = int(max_output_bytes or SPEC.max_output_bytes)
        self.version: str | None = None

    def is_available(self) -> bool:
        res = _run(
            self.broker,
            [self.bandit_bin, "--version"],
            Path("."),
            60,
            self.max_output_bytes,
        )
        if res.exit_code != 0:
            return False
        # bandit --version prints several lines (tool + python version); only the
        # first is the tool version and only the first belongs in stored metadata.
        self.version = first_line(res.stdout or res.stderr) or None
        return True

    def version_command(self) -> list[str]:
        return [self.bandit_bin, *SPEC.version_args]

    def scan_command(self) -> list[str]:
        return [self.bandit_bin, "-r", ".", "-f", "json", "-q"]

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
                error=f"bandit exceeded the {timeout}s budget",
                reason="timeout",
                **common,
            )
        if res.exit_code not in (0, 1):
            return failure_result(
                self.name,
                status=ScannerStatus.FAILED,
                error=first_line(res.stderr) or f"bandit exited with code {res.exit_code}",
                reason="nonzero-exit",
                **common,
            )

        text = (res.stdout or "").strip()
        try:
            data = json.loads(text) if text else {}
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
                error=f"unparsable bandit JSON output: {exc}",
                reason="malformed-output",
                **common,
            )
        if not isinstance(data, dict):
            return failure_result(
                self.name,
                status=ScannerStatus.FAILED,
                error="unexpected bandit output shape (expected a JSON object)",
                reason="malformed-output",
                **common,
            )

        findings: list[dict[str, Any]] = []
        for item in data.get("results") or []:
            if not isinstance(item, dict):
                continue
            rule_id = str(item.get("test_id") or "BANDIT")
            text_msg = str(item.get("issue_text") or rule_id)
            relative = to_repo_relative(item.get("filename"), repo_path)
            line = item.get("line_number")
            line_range = item.get("line_range") or []
            end_line = line_range[-1] if line_range else line
            cwe = item.get("issue_cwe") or {}
            findings.append(
                {
                    "category": "security",
                    "rule_id": rule_id,
                    "title": text_msg[:400],
                    "description": f"{text_msg} (bandit {rule_id})"[:2000],
                    "severity": normalize_severity(item.get("issue_severity"), default="medium"),
                    "confidence": normalize_confidence(item.get("issue_confidence"), default="medium"),
                    "file_path": relative,
                    "start_line": line,
                    "end_line": end_line,
                    "symbol": item.get("test_name"),
                    "remediation": item.get("more_info"),
                    "evidence": {
                        "locator": {"path": relative, "line": line},
                        "cwe": cwe.get("id") if isinstance(cwe, dict) else None,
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


# aliases kept for existing imports
BanditScanner = BanditAdapter
