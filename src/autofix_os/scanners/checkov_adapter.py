"""Checkov adapter -- infrastructure-as-code misconfiguration scanning.

This adapter is **experimental**: registered and runnable when explicitly
enabled, but not part of the validated Phase 2 matrix, so ``spec.supported`` is
``False``. Checkov downloads policy bundles on first use, but can also run
offline from its bundled policies; network use here is per-CLI behaviour and is
reported, never assumed.

Output shape parsed (``checkov -d . -o json --quiet``): a single framework block
or an **array** of them (one per framework), each shaped::

    {"check_type": "dockerfile", "results": {
        "passed_checks": [...], "failed_checks": [
            {"check_id": "CKV_DOCKER_2", "check_name": "...",
             "file_path": "/Dockerfile", "file_line_range": [1, 10],
             "severity": "HIGH", "resource": "..."}]}}

Checkov's ``file_path`` is root-anchored (leading ``/``), so it is relativised
like every other scanner path before it is stored.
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
    scanner_id="checkov",
    display_name="Checkov",
    category="iac",
    capabilities=("iac", "misconfiguration", "policy"),
    languages=frozenset(),  # IaC frameworks are file-shaped, not language-shaped
    executable="checkov",
    version_args=("--version",),
    requires_network=False,
    severity_map=(
        ("CRITICAL", "critical"),
        ("HIGH", "high"),
        ("MEDIUM", "medium"),
        ("LOW", "low"),
        ("INFO", "info"),
    ),
    supported=False,
    doc_url="https://www.checkov.io/",
    notes="Experimental. Scans Terraform/CloudFormation/Kubernetes/Dockerfile and similar IaC.",
)


def _run(broker: BrokerLike, command: list[str], cwd: Path, timeout: int) -> ExecutionResult:
    """Dispatch *command* through the injected broker, else the default runner."""
    return run_via_broker(broker, command, cwd, timeout)


class CheckovAdapter:
    name = SPEC.scanner_id
    spec = SPEC

    def __init__(self, checkov_bin: str = "checkov", broker: BrokerLike = None) -> None:
        self.checkov_bin = checkov_bin
        self.broker = broker
        self.version: str | None = None

    def is_available(self) -> bool:
        res = _run(self.broker, [self.checkov_bin, *SPEC.version_args], Path("."), 60)
        text = (res.stdout or res.stderr).strip()
        # checkov historically exits 1 for "checks failed" even during --version
        if res.exit_code not in (0, 1) and not text:
            return False
        self.version = text or None
        return True

    def version_command(self) -> list[str]:
        return [self.checkov_bin, *SPEC.version_args]

    def scan_command(self) -> list[str]:
        return [self.checkov_bin, "-d", ".", "-o", "json", "--quiet"]

    def parse_output(self, stdout: str, repo_path: str) -> list[dict[str, Any]]:
        """Parse checkov JSON (one block or a list of blocks) into finding dicts."""
        text = (stdout or "").strip()
        if not text:
            return []
        data = json.loads(text)
        blocks: list[Any] = data if isinstance(data, list) else [data]
        findings: list[dict[str, Any]] = []
        for block in blocks:
            if not isinstance(block, dict):
                continue
            check_type = block.get("check_type")
            results = block.get("results")
            failed = results.get("failed_checks") if isinstance(results, dict) else None
            for item in failed or []:
                if not isinstance(item, dict):
                    continue
                line_range = item.get("file_line_range")
                if not isinstance(line_range, list):
                    line_range = []
                start_line = line_range[0] if line_range else None
                end_line = line_range[1] if len(line_range) > 1 else start_line
                rule_id = str(item.get("check_id") or "CHECKOV")
                name = str(item.get("check_name") or rule_id)
                relative = to_repo_relative(item.get("file_path"), repo_path)
                findings.append(
                    {
                        "category": "iac",
                        "rule_id": rule_id,
                        "title": name[:400],
                        "description": f"{name} (checkov {rule_id})"[:2000],
                        "severity": normalize_severity(item.get("severity"), default="medium"),
                        "confidence": normalize_confidence(item.get("confidence"), default="high"),
                        "file_path": relative,
                        "start_line": start_line,
                        "end_line": end_line,
                        "start_column": None,
                        "end_column": None,
                        "symbol": str(item.get("resource")) if item.get("resource") else None,
                        "remediation": item.get("guideline"),
                        "evidence": {
                            "locator": {"path": relative, "line": start_line},
                            "check_type": check_type,
                            "resource": item.get("resource"),
                            "reported_severity": item.get("severity"),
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
                error=f"checkov exceeded the {timeout}s budget",
                reason="timeout",
                **common,
            )
        # exit 0 = all checks passed, 1 = failed checks found, anything else = failure
        if res.exit_code not in (0, 1):
            return failure_result(
                self.name,
                status=ScannerStatus.FAILED,
                error=first_line(res.stderr) or f"checkov exited with code {res.exit_code}",
                reason="nonzero-exit",
                **common,
            )
        try:
            findings = self.parse_output(res.stdout or "", repo_path)
        except (json.JSONDecodeError, ValueError) as exc:
            return failure_result(
                self.name,
                status=ScannerStatus.FAILED,
                error=f"unparsable checkov JSON output: {exc}",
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


CheckovScanner = CheckovAdapter
