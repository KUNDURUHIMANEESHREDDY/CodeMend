"""Trivy adapter -- filesystem vulnerability and misconfiguration scanning.

This adapter is **experimental**: registered and runnable when explicitly
enabled, but not part of the validated Phase 2 matrix, so ``spec.supported`` is
``False``. Trivy needs network egress to download its vulnerability and
misconfiguration databases, which is why ``requires_network`` is declared.

Output shape parsed (``trivy fs --format json .``)::

    {"Results": [{"Target": "<path>", "Class": "...",
                  "Vulnerabilities": [{"VulnerabilityID", "PkgName",
                                       "InstalledVersion", "FixedVersion",
                                       "Severity", "Title", "Description"}],
                  "Misconfigurations": [{"ID", "Title", "Severity",
                                         "Description", "Resolution"}]}]}

Vulnerabilities map to the ``dependency`` category, misconfigurations to ``iac``.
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
    scanner_id="trivy",
    display_name="Trivy",
    category="dependency",
    capabilities=("dependency_vulnerabilities", "iac", "misconfiguration"),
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
            "yaml",
            "json",
            "dockerfile",
        }
    ),
    executable="trivy",
    version_args=("--version",),
    requires_network=True,
    severity_map=(
        ("CRITICAL", "critical"),
        ("HIGH", "high"),
        ("MEDIUM", "medium"),
        ("LOW", "low"),
        ("UNKNOWN", "medium"),
    ),
    supported=False,
    doc_url="https://trivy.dev/",
    notes="Experimental. Advisory lookups require network egress; failure is never reported as clean.",
)


def _run(broker: BrokerLike, command: list[str], cwd: Path, timeout: int) -> ExecutionResult:
    """Dispatch *command* through the injected broker, else the default runner."""
    return run_via_broker(broker, command, cwd, timeout)


class TrivyAdapter:
    name = SPEC.scanner_id
    spec = SPEC

    def __init__(self, trivy_bin: str = "trivy", broker: BrokerLike = None) -> None:
        self.trivy_bin = trivy_bin
        self.broker = broker
        self.version: str | None = None

    def is_available(self) -> bool:
        res = _run(self.broker, [self.trivy_bin, *SPEC.version_args], Path("."), 60)
        text = (res.stdout or res.stderr).strip()
        if res.exit_code != 0 and not text:
            return False
        self.version = text or None
        return True

    def version_command(self) -> list[str]:
        return [self.trivy_bin, *SPEC.version_args]

    def scan_command(self) -> list[str]:
        return [self.trivy_bin, "fs", "--format", "json", "."]

    def parse_output(self, stdout: str, repo_path: str) -> list[dict[str, Any]]:
        """Parse a trivy JSON report into normalized finding dicts."""
        text = (stdout or "").strip()
        if not text:
            return []
        data = json.loads(text)
        if not isinstance(data, dict):
            raise ValueError("unexpected trivy output shape (expected a JSON object)")
        findings: list[dict[str, Any]] = []
        for result in data.get("Results") or []:
            if not isinstance(result, dict):
                continue
            target = result.get("Target")
            relative = to_repo_relative(target, repo_path)
            for vuln in result.get("Vulnerabilities") or []:
                if not isinstance(vuln, dict):
                    continue
                rule_id = str(vuln.get("VulnerabilityID") or "TRIVY")
                package = vuln.get("PkgName") or vuln.get("PkgID")
                title = str(vuln.get("Title") or rule_id)
                fixed = vuln.get("FixedVersion")
                findings.append(
                    {
                        "category": "dependency",
                        "rule_id": rule_id,
                        "title": title[:400],
                        "description": (
                            f"{vuln.get('Description') or title} "
                            f"(package {package} {vuln.get('InstalledVersion') or 'unknown'})"
                        )[:2000],
                        "severity": normalize_severity(vuln.get("Severity"), default="medium"),
                        "confidence": "high",
                        "file_path": relative,
                        "start_line": None,
                        "end_line": None,
                        "start_column": None,
                        "end_column": None,
                        "symbol": str(package) if package else None,
                        "remediation": f"Upgrade {package} to {fixed}" if fixed else None,
                        "evidence": {
                            "locator": {"path": relative, "line": None},
                            "class": result.get("Class"),
                            "package": package,
                            "installed_version": vuln.get("InstalledVersion"),
                            "fixed_version": fixed,
                            "raw": vuln,
                        },
                    }
                )
            for misconfig in result.get("Misconfigurations") or []:
                if not isinstance(misconfig, dict):
                    continue
                rule_id = str(misconfig.get("ID") or misconfig.get("AVDID") or "TRIVY")
                title = str(misconfig.get("Title") or rule_id)
                findings.append(
                    {
                        "category": "iac",
                        "rule_id": rule_id,
                        "title": title[:400],
                        "description": f"{misconfig.get('Description') or title} (trivy {rule_id})"[:2000],
                        "severity": normalize_severity(misconfig.get("Severity"), default="medium"),
                        "confidence": normalize_confidence(misconfig.get("Confidence"), default="high"),
                        "file_path": relative,
                        "start_line": None,
                        "end_line": None,
                        "start_column": None,
                        "end_column": None,
                        "symbol": str(misconfig.get("ID")) if misconfig.get("ID") else None,
                        "remediation": misconfig.get("Resolution"),
                        "evidence": {
                            "locator": {"path": relative, "line": None},
                            "class": result.get("Class"),
                            "status": misconfig.get("Status"),
                            "raw": misconfig,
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
                error=f"trivy exceeded the {timeout}s budget",
                reason="timeout",
                **common,
            )
        # exit 0 = no findings, 1 = findings, anything else = failure
        if res.exit_code not in (0, 1):
            return failure_result(
                self.name,
                status=ScannerStatus.FAILED,
                error=first_line(res.stderr) or f"trivy exited with code {res.exit_code}",
                reason="nonzero-exit",
                **common,
            )
        try:
            findings = self.parse_output(res.stdout or "", repo_path)
        except (json.JSONDecodeError, ValueError) as exc:
            return failure_result(
                self.name,
                status=ScannerStatus.FAILED,
                error=f"unparsable trivy JSON output: {exc}",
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


TrivyScanner = TrivyAdapter
