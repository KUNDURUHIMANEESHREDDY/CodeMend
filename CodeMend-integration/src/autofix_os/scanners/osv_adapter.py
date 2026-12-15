"""OSV-Scanner adapter -- dependency vulnerability scanning via the OSV database.

This adapter is **experimental**: registered and runnable when explicitly
enabled, but not part of the validated Phase 2 matrix, so ``spec.supported`` is
``False``. OSV-Scanner queries the OSV.dev API, so ``requires_network`` is
declared.

Two output generations are parsed, because the tool changed shape between
releases::

    # v1+ : results[].packages[].vulnerabilities[]
    {"results": [{"source": {"path": "poetry.lock"},
                  "packages": [{"package": {"name": "requests", "version": "2.19.0"},
                                "vulnerabilities": [{"id": "GHSA-...", "summary": "...",
                                                     "details": "...", "aliases": [...]}]}]}]}

    # legacy : vulnerabilities[]
    {"vulnerabilities": [{"id": "OSV-...", "summary": "...", "details": "..."}]}

OSV advisories carry no severity, so severities are reported at the documented
default (``high``) rather than inventing precision; the advisory id is the rule
id and the package is the symbol.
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
    scanner_id="osv-scanner",
    display_name="OSV-Scanner",
    category="dependency",
    capabilities=("dependency_vulnerabilities", "advisory_lookup", "sbom"),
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
    executable="osv-scanner",
    version_args=("--version",),
    requires_network=True,
    severity_map=(("default", "high"),),
    supported=False,
    doc_url="https://google.github.io/osv-scanner/",
    notes="Experimental. Advisories come from osv.dev, so network egress is required.",
)


def _run(broker: BrokerLike, command: list[str], cwd: Path, timeout: int) -> ExecutionResult:
    """Dispatch *command* through the injected broker, else the default runner."""
    return run_via_broker(broker, command, cwd, timeout)


class OSVScannerAdapter:
    name = SPEC.scanner_id
    spec = SPEC

    def __init__(self, osv_bin: str = "osv-scanner", broker: BrokerLike = None) -> None:
        self.osv_bin = osv_bin
        self.broker = broker
        self.version: str | None = None

    def is_available(self) -> bool:
        res = _run(self.broker, [self.osv_bin, *SPEC.version_args], Path("."), 30)
        # osv-scanner prints its version banner and has historically exited 1.
        text = (res.stdout or res.stderr).strip()
        if res.exit_code != 0 and not text:
            return False
        self.version = text or None
        return True

    def version_command(self) -> list[str]:
        return [self.osv_bin, *SPEC.version_args]

    def scan_command(self) -> list[str]:
        return [self.osv_bin, "scan", "--json", "."]

    def _finding(
        self,
        vuln: dict[str, Any],
        *,
        repo_path: str,
        package: dict[str, Any] | None,
        manifest: str | None,
    ) -> dict[str, Any]:
        rule_id = str(vuln.get("id") or "OSV")
        title = str(vuln.get("summary") or rule_id)
        description = str(vuln.get("details") or title)
        package_name = None
        if isinstance(package, dict):
            package_name = package.get("name")
        relative = to_repo_relative(manifest, repo_path)
        return {
            "category": "dependency",
            "rule_id": rule_id,
            "title": title[:400],
            "description": description[:2000],
            "severity": normalize_severity(vuln.get("severity"), default="high"),
            "confidence": "high",
            "file_path": relative,
            "start_line": None,
            "end_line": None,
            "start_column": None,
            "end_column": None,
            "symbol": str(package_name) if package_name else None,
            "remediation": (
                f"Upgrade {package_name} to a fixed release"
                if package_name
                else "Review the affected dependency for a fixed release"
            ),
            "evidence": {
                "locator": {"path": relative, "line": None},
                "package": package,
                "aliases": vuln.get("aliases"),
                "raw": vuln,
            },
        }

    def parse_output(self, stdout: str, repo_path: str) -> list[dict[str, Any]]:
        """Parse either OSV-Scanner output generation into normalized findings."""
        text = (stdout or "").strip()
        if not text:
            return []
        data = json.loads(text)
        if not isinstance(data, dict):
            raise ValueError("unexpected osv-scanner output shape (expected a JSON object)")
        findings: list[dict[str, Any]] = []
        # shape 1: results[].packages[].vulnerabilities[]
        for result in data.get("results") or []:
            if not isinstance(result, dict):
                continue
            source = result.get("source")
            manifest = source.get("path") if isinstance(source, dict) else None
            for pkg in result.get("packages") or []:
                if not isinstance(pkg, dict):
                    continue
                package = pkg.get("package") if isinstance(pkg.get("package"), dict) else {}
                for vuln in pkg.get("vulnerabilities") or []:
                    if isinstance(vuln, dict):
                        findings.append(
                            self._finding(
                                vuln, repo_path=repo_path, package=package, manifest=manifest
                            )
                        )
        # shape 2 (legacy): vulnerabilities[] with no package context
        for vuln in data.get("vulnerabilities") or []:
            if isinstance(vuln, dict):
                findings.append(
                    self._finding(vuln, repo_path=repo_path, package=None, manifest=None)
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
                error=f"osv-scanner exceeded the {timeout}s budget",
                reason="timeout",
                **common,
            )
        # exit 0 = no vulnerabilities, 1 = vulnerabilities found, else failure
        if res.exit_code not in (0, 1):
            return failure_result(
                self.name,
                status=ScannerStatus.FAILED,
                error=first_line(res.stderr) or f"osv-scanner exited with code {res.exit_code}",
                reason="nonzero-exit",
                **common,
            )
        try:
            findings = self.parse_output(res.stdout or "", repo_path)
        except (json.JSONDecodeError, ValueError) as exc:
            return failure_result(
                self.name,
                status=ScannerStatus.FAILED,
                error=f"unparsable osv-scanner JSON output: {exc}",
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


OsvScannerAdapter = OSVScannerAdapter
OsvAdapter = OSVScannerAdapter
OSVAdapter = OSVScannerAdapter
