"""Semgrep adapter -- multi-language pattern-based static analysis.

This adapter is **experimental**: registered and runnable when explicitly
enabled, but not part of the validated Phase 2 matrix, so ``spec.supported`` is
``False``. It needs network egress only to fetch remote rulesets; a local
``--config`` does not, which is why network use is *declared* here rather than
enforced.

Output shape parsed (``semgrep scan --json --quiet .``)::

    {"results": [{"check_id", "path", "start": {"line", "col"},
                  "end": {"line", "col"},
                  "extra": {"message", "severity", "metadata"}}],
     "errors": [...], "paths": {...}}

``extra.severity`` is one of ``ERROR``/``WARNING``/``INFO``.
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
    normalize_confidence,
    normalize_severity,
    to_repo_relative,
)
from autofix_os.scanners.broker import BrokerLike, ExecutionResult, run_via_broker
from autofix_os.scanners.matrix import applicability_reason

SPEC = ScannerSpec(
    scanner_id="semgrep",
    display_name="Semgrep",
    category="security",
    capabilities=("security", "static_analysis", "pattern_rules"),
    languages=frozenset(
        {
            "python",
            "javascript",
            "typescript",
            "java",
            "kotlin",
            "go",
            "rust",
            "c",
            "cpp",
            "csharp",
            "ruby",
            "php",
        }
    ),
    executable="semgrep",
    version_args=("--version",),
    requires_network=True,
    severity_map=(("ERROR", "high"), ("WARNING", "medium"), ("INFO", "low")),
    supported=False,
    doc_url="https://semgrep.dev/docs/",
    notes="Experimental. Remote rulesets require network egress; a local --config does not.",
)

#: ``extra.severity`` -> AutoFix severity. Anything unknown degrades to medium.
_SEVERITY_MAP = {"ERROR": "high", "WARNING": "medium", "INFO": "low"}


def _run(broker: BrokerLike, command: list[str], cwd: Path, timeout: int) -> ExecutionResult:
    """Dispatch *command* through the injected broker, else the default runner."""
    return run_via_broker(broker, command, cwd, timeout)


def _as_dict(value: Any) -> dict[str, Any]:
    """Narrow a decoded JSON value to a mapping, or an empty mapping."""
    if isinstance(value, dict):
        return {str(key): item for key, item in value.items()}
    return {}


def _confidence_of(extra: dict[str, Any]) -> str:
    """Semgrep reports confidence under ``extra.confidence`` or ``extra.metadata``."""
    reported = extra.get("confidence")
    if reported is None:
        reported = _as_dict(extra.get("metadata")).get("confidence")
    return normalize_confidence(reported, default="high")


def _remediation_of(extra: dict[str, Any]) -> str | None:
    fix = _as_dict(extra.get("metadata")).get("fix")
    return str(fix) if fix is not None else None


class SemgrepAdapter:
    name = SPEC.scanner_id
    spec = SPEC

    def __init__(self, semgrep_bin: str = "semgrep", broker: BrokerLike = None) -> None:
        self.semgrep_bin = semgrep_bin
        self.broker = broker
        self.version: str | None = None

    def is_available(self) -> bool:
        res = _run(self.broker, [self.semgrep_bin, *SPEC.version_args], Path("."), 60)
        if res.exit_code != 0:
            return False
        self.version = (res.stdout or res.stderr).strip() or None
        return True

    def version_command(self) -> list[str]:
        return [self.semgrep_bin, *SPEC.version_args]

    def scan_command(self) -> list[str]:
        return [self.semgrep_bin, "scan", "--json", "--quiet", "."]

    def parse_output(self, stdout: str, repo_path: str) -> list[dict[str, Any]]:
        """Parse a semgrep JSON document into normalized finding dicts."""
        text = (stdout or "").strip()
        if not text:
            return []
        data = json.loads(text)
        if not isinstance(data, dict):
            raise ValueError("unexpected semgrep output shape (expected a JSON object)")
        findings: list[dict[str, Any]] = []
        for item in data.get("results") or []:
            if not isinstance(item, dict):
                continue
            extra: dict[str, Any] = _as_dict(item.get("extra"))
            start: dict[str, Any] = _as_dict(item.get("start"))
            end: dict[str, Any] = _as_dict(item.get("end"))
            rule_id = str(item.get("check_id") or "SEMGREP")
            message = str(extra.get("message") or rule_id)
            relative = to_repo_relative(item.get("path"), repo_path)
            reported = str(extra.get("severity") or "").upper()
            severity = _SEVERITY_MAP.get(reported)
            findings.append(
                {
                    "category": "security",
                    "rule_id": rule_id,
                    "title": message[:400],
                    "description": f"{message} (semgrep {rule_id})"[:2000],
                    "severity": normalize_severity(severity, default="medium"),
                    "confidence": _confidence_of(extra),
                    "file_path": relative,
                    "start_line": start.get("line"),
                    "end_line": end.get("line") or start.get("line"),
                    "start_column": start.get("col"),
                    "end_column": end.get("col"),
                    "symbol": rule_id,
                    "remediation": _remediation_of(extra),
                    "evidence": {
                        "locator": {"path": relative, "line": start.get("line")},
                        "severity_basis": "semgrep-severity" if reported in _SEVERITY_MAP else "default:medium",
                        "reported_severity": extra.get("severity"),
                        "raw": item,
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
                error=f"semgrep exceeded the {timeout}s budget",
                reason="timeout",
                **common,
            )
        if res.exit_code not in (0, 1):
            return failure_result(
                self.name,
                status=ScannerStatus.FAILED,
                error=first_line(res.stderr) or f"semgrep exited with code {res.exit_code}",
                reason="nonzero-exit",
                **common,
            )
        try:
            findings = self.parse_output(res.stdout or "", repo_path)
        except (json.JSONDecodeError, ValueError) as exc:
            return failure_result(
                self.name,
                status=ScannerStatus.FAILED,
                error=f"unparsable semgrep JSON output: {exc}",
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


SemgrepScanner = SemgrepAdapter
