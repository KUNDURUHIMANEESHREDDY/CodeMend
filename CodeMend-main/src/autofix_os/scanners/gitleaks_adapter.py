"""Gitleaks adapter -- git-history and working-tree secret detection.

This adapter is **experimental**: registered and runnable when explicitly
enabled, but not part of the validated Phase 2 matrix, so ``spec.supported`` is
``False``. It works entirely offline.

Output shape parsed (``gitleaks detect --source . --report-format json
--report-path - --no-banner``): a JSON **array** of leaks, each with ``RuleID``,
``Description``, ``File``, ``StartLine``, ``EndLine``, ``Secret``, ``Match``,
``Entropy``, ``Commit`` and ``Author``. Gitleaks reports the *matched secret* in
``Secret``/``Match``, so every stored evidence payload is redacted first: a scan
must never persist a live credential.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from autofix_os.config.redaction import redact_dict
from autofix_os.scanners.adapter import (
    PARSER_CONTRACT_VERSION,
    ScannerResult,
    ScannerSpec,
    ScannerStatus,
    failure_result,
    first_line,
    normalize_confidence,
    normalize_severity,
    to_repo_relative,
)
from autofix_os.scanners.broker import BrokerLike, ExecutionResult, run_via_broker
from autofix_os.scanners.matrix import applicability_reason

SPEC = ScannerSpec(
    scanner_id="gitleaks",
    display_name="Gitleaks",
    category="secret",
    capabilities=("secret_detection", "git_history", "working_tree"),
    languages=frozenset(),  # language-agnostic
    executable="gitleaks",
    version_args=("version",),
    requires_network=False,
    severity_map=(("high", "high"), ("medium", "medium"), ("low", "low")),
    supported=False,
    doc_url="https://github.com/gitleaks/gitleaks",
    notes="Experimental. Offline; every evidence payload is redacted before storage.",
)


def _run(broker: BrokerLike, command: list[str], cwd: Path, timeout: int) -> ExecutionResult:
    """Dispatch *command* through the injected broker, else the default runner."""
    return run_via_broker(broker, command, cwd, timeout)


class GitleaksAdapter:
    name = SPEC.scanner_id
    spec = SPEC

    def __init__(self, gitleaks_bin: str = "gitleaks", broker: BrokerLike = None) -> None:
        self.gitleaks_bin = gitleaks_bin
        self.broker = broker
        self.version: str | None = None

    def is_available(self) -> bool:
        res = _run(self.broker, [self.gitleaks_bin, *SPEC.version_args], Path("."), 30)
        # ``gitleaks version`` historically prints the version to stdout and can
        # exit non-zero; a non-empty version string is the real signal.
        text = (res.stdout or res.stderr).strip()
        if res.exit_code != 0 and not text:
            return False
        self.version = text or None
        return True

    def version_command(self) -> list[str]:
        return [self.gitleaks_bin, *SPEC.version_args]

    def scan_command(self) -> list[str]:
        return [
            self.gitleaks_bin,
            "detect",
            "--source",
            ".",
            "--report-format",
            "json",
            "--report-path",
            "-",
            "--no-banner",
        ]

    def parse_output(self, stdout: str, repo_path: str) -> list[dict[str, Any]]:
        """Parse a gitleaks JSON report into normalized finding dicts."""
        text = (stdout or "").strip()
        if not text:
            return []
        data = json.loads(text)
        if isinstance(data, dict):
            data = data.get("findings") or data.get("Findings") or []
        if not isinstance(data, list):
            raise ValueError("unexpected gitleaks output shape (expected a JSON array)")
        findings: list[dict[str, Any]] = []
        for item in data:
            if not isinstance(item, dict):
                continue
            rule_id = str(item.get("RuleID") or item.get("rule_id") or "GITLEAKS")
            description = str(item.get("Description") or item.get("description") or rule_id)
            relative = to_repo_relative(item.get("File") or item.get("file"), repo_path)
            start_line = item.get("StartLine") or item.get("start_line")
            end_line = item.get("EndLine") or item.get("end_line") or start_line
            # ``redact_dict`` masks the value of any secret-shaped key, so
            # Secret/Match never reach storage.
            redacted = redact_dict(dict(item))
            findings.append(
                {
                    "category": "secret",
                    "rule_id": rule_id,
                    "title": description[:400],
                    "description": (
                        f"{description} (gitleaks {rule_id}). The matched value is not stored; "
                        "verify and rotate the credential if it is real."
                    )[:2000],
                    "severity": normalize_severity(item.get("Severity"), default="high"),
                    "confidence": normalize_confidence(item.get("Confidence"), default="high"),
                    "file_path": relative,
                    "start_line": start_line,
                    "end_line": end_line,
                    "start_column": item.get("StartColumn") or item.get("start_column"),
                    "end_column": item.get("EndColumn") or item.get("end_column"),
                    "symbol": rule_id,
                    "remediation": "Rotate the credential and purge it from git history if it is real.",
                    "evidence": {
                        "locator": {"path": relative, "line": start_line},
                        "commit": item.get("Commit") or item.get("commit"),
                        "entropy": item.get("Entropy") or item.get("entropy"),
                        "raw": redacted,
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
                error=f"gitleaks exceeded the {timeout}s budget",
                reason="timeout",
                **common,
            )
        # exit 0 = no leaks, 1 = leaks found, anything else = invocation failure
        if res.exit_code not in (0, 1):
            return failure_result(
                self.name,
                status=ScannerStatus.FAILED,
                error=first_line(res.stderr) or f"gitleaks exited with code {res.exit_code}",
                reason="nonzero-exit",
                **common,
            )
        try:
            findings = self.parse_output(res.stdout or "", repo_path)
        except (json.JSONDecodeError, ValueError) as exc:
            return failure_result(
                self.name,
                status=ScannerStatus.FAILED,
                error=f"unparsable gitleaks JSON output: {exc}",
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


GitleaksScanner = GitleaksAdapter
