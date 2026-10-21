"""pip-audit adapter -- real dependency vulnerability scanning (Phase 2 matrix).

Verified against ``pip-audit 2.10.1``:

* ``pip-audit -r <requirements file> --format json --progress-spinner off``
* exit ``0`` = no known vulnerabilities, ``1`` = vulnerabilities found,
  anything else = failure (network/advisory-service problems land here)
* JSON shape ``{"dependencies": [{"name", "version", "vulns": [{"id",
  "fix_versions", "aliases", "description"}]}], "fixes": []}``
* **the tool emits the same advisory more than once per package** (observed with
  PYSEC-2021-142), so results are de-duplicated by ``(file, package, version, id)``.

Requires network egress: advisory data comes from the PyPI advisory service (or
OSV). That is declared in the spec, reported per run, and a failure here is
never reported as "clean".

Severity is *not* provided by pip-audit. Rather than inventing precision, the
documented matrix rule is applied and recorded in the evidence:

* advisory carries a published ``CVE-*``/``GHSA-*`` alias -> ``high``
* advisory has no such alias -> ``medium``
* ``evidence.severity_basis`` always states which rule produced the severity.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from autofix_os.scanners.adapter import (
    PARSER_CONTRACT_VERSION,
    ScannerResult,
    ScannerSpec,
    ScannerStatus,
    failure_result,
    first_line,
)
from autofix_os.scanners.broker import BrokerLike, ExecutionResult, run_via_broker
from autofix_os.scanners.matrix import applicability_reason, find_manifests

SPEC = ScannerSpec(
    scanner_id="pip-audit",
    display_name="pip-audit",
    category="dependency",
    capabilities=("dependency_vulnerabilities", "advisory_lookup"),
    languages=frozenset({"python"}),
    executable="pip-audit",
    version_args=("--version",),
    requires_network=True,
    requires_files=("requirements*.txt",),
    severity_map=(("cve-alias", "high"), ("no-cve-alias", "medium")),
    doc_url="https://pypi.org/project/pip-audit/",
    notes="Narrow Phase 2 scope: audits requirements*.txt manifests only. "
    "Severity is a documented matrix mapping because pip-audit does not emit one.",
)

_CVE_PREFIXES = ("CVE-", "GHSA-")


def _network_tests_enabled() -> bool:
    """True when the operator explicitly opted into network-dependent scans."""
    return os.environ.get("AUTOFIX_NETWORK_TESTS") == "1"


def _resolve_wheelhouse() -> tuple[Path | None, str | None]:
    """Resolve ``AUTOFIX_WHEELHOUSE`` to a validated local directory.

    Returns ``(path, None)`` on success, ``(None, reason)`` when unset or invalid.
    Only local directories are accepted: remote URLs, traversal segments and
    missing paths are rejected (see AppSec review). Validation happens at call
    time so tests/env can override.
    """
    raw = os.environ.get("AUTOFIX_WHEELHOUSE")
    if raw is None or raw.strip() == "":
        return None, None
    value = raw.strip()
    if "://" in value or value.lower().startswith(("http:", "https:", "ftp:")):
        return None, "AUTOFIX_WHEELHOUSE must be a local directory, not a URL"
    try:
        candidate = Path(value).expanduser().resolve()
    except (OSError, RuntimeError, ValueError):
        return None, "AUTOFIX_WHEELHOUSE could not be resolved"
    if ".." in Path(value).parts:
        return None, "AUTOFIX_WHEELHOUSE must not contain traversal segments"
    if not candidate.exists():
        return None, f"AUTOFIX_WHEELHOUSE does not exist: {candidate}"
    if not candidate.is_dir():
        return None, f"AUTOFIX_WHEELHOUSE is not a directory: {candidate}"
    return candidate, None


def _gate_reason() -> str | None:
    """Return a skip reason when pip-audit may not run, else None."""
    if _network_tests_enabled():
        return None
    wheelhouse, err = _resolve_wheelhouse()
    if wheelhouse is not None:
        return None
    if err is not None:
        return f"pip-audit skipped: {err}"
    return (
        "pip-audit requires network egress; set AUTOFIX_NETWORK_TESTS=1 "
        "or AUTOFIX_WHEELHOUSE=/path/to/wheelhouse"
    )


def _run(broker: BrokerLike, command: list[str], cwd: Path, timeout: int) -> ExecutionResult:
    """Dispatch *command* through the injected broker, else the default runner."""
    return run_via_broker(broker, command, cwd, timeout)


def has_published_alias(aliases: list[str] | None) -> bool:
    """True when the advisory carries a published CVE/GHSA identifier."""
    return any(str(a).upper().startswith(_CVE_PREFIXES) for a in (aliases or []))


class PipAuditAdapter:
    name = SPEC.scanner_id
    spec = SPEC

    def __init__(self, pip_audit_bin: str = "pip-audit", broker: BrokerLike = None):
        self.pip_audit_bin = pip_audit_bin
        self.broker = broker
        self.version: str | None = None

    def is_available(self) -> bool:
        res = _run(self.broker, [self.pip_audit_bin, "--version"], Path("."), 120)
        if res.exit_code != 0:
            return False
        self.version = (res.stdout or res.stderr).strip() or None
        return True

    def version_command(self) -> list[str]:
        return [self.pip_audit_bin, *SPEC.version_args]

    def scan_command(self, requirements_file: str) -> list[str]:
        command = [
            self.pip_audit_bin,
            "-r",
            requirements_file,
            "--format",
            "json",
            "--progress-spinner",
            "off",
            # The requirements file is repository-controlled, and pip resolves
            # it: without this, a pinned source distribution would be
            # PREPARED, which runs that package's build backend -- on the host,
            # as the operator. Only pre-built wheels are ever resolved, so no
            # build backend runs for a repository the scanner is examining.
            "--only-binary",
            ":all:",
        ]
        wheelhouse, _ = _resolve_wheelhouse()
        if wheelhouse is not None:
            command.extend(["--find-links", str(wheelhouse)])
        return command

    def parse_output(
        self,
        stdout: str,
        repo_path: str,
        requirements_file: str,
    ) -> list[dict[str, Any]]:
        """Parse one pip-audit JSON document into normalized finding dicts."""
        text = (stdout or "").strip()
        if not text:
            return []
        data = json.loads(text)
        if not isinstance(data, dict):
            raise ValueError("unexpected pip-audit output shape (expected a JSON object)")
        findings: list[dict[str, Any]] = []
        for dependency in data.get("dependencies") or []:
            if not isinstance(dependency, dict):
                continue
            package = str(dependency.get("name") or "unknown")
            version = str(dependency.get("version") or "unknown")
            for vuln in dependency.get("vulns") or []:
                if not isinstance(vuln, dict):
                    continue
                advisory_id = str(vuln.get("id") or "PIP-AUDIT")
                aliases = [str(a) for a in (vuln.get("aliases") or [])]
                fix_versions = [str(v) for v in (vuln.get("fix_versions") or [])]
                published = has_published_alias(aliases)
                severity = "high" if published else "medium"
                description = str(vuln.get("description") or "")
                fix_text = f" Fixed in: {', '.join(fix_versions)}." if fix_versions else ""
                findings.append(
                    {
                        "category": "dependency",
                        "rule_id": advisory_id,
                        "title": f"{package} {version} is affected by {advisory_id}"[:400],
                        "description": (f"{description}{fix_text}")[:2000],
                        "severity": severity,
                        "confidence": "high",
                        "file_path": requirements_file,
                        "start_line": None,
                        "end_line": None,
                        "symbol": package,
                        "remediation": (
                            f"Upgrade {package} to {', '.join(fix_versions)}"
                            if fix_versions
                            else f"Review {package} for a fixed release"
                        ),
                        "evidence": {
                            "locator": {"path": requirements_file, "line": None},
                            "package": package,
                            "installed_version": version,
                            "advisory_id": advisory_id,
                            "aliases": aliases,
                            "fix_versions": fix_versions,
                            "severity_basis": ("matrix:cve-alias" if published else "matrix:no-cve-alias"),
                            "raw": vuln,
                        },
                    }
                )
        return findings

    def run(
        self,
        repo_path: str,
        timeout: int = 300,
        *,
        languages: dict[str, float] | None = None,
    ) -> ScannerResult:
        manifests = find_manifests(repo_path, SPEC.requires_files)
        probe_command = self.scan_command(manifests[0]) if manifests else [self.pip_audit_bin]
        reason = applicability_reason(SPEC, repo_path, languages)
        if reason is not None:
            return failure_result(
                self.name,
                status=ScannerStatus.UNSUPPORTED,
                error=reason,
                reason=reason,
                command=probe_command,
            )
        command = probe_command
        # Network gate: pip-audit needs egress (or a validated local wheelhouse).
        # When neither is available, skip without spawning the subprocess so the
        # run is never mistaken for a clean scan. Broker-injected (test) runs
        # bypass this gate because the broker controls execution.
        if self.broker is None:
            gate = _gate_reason()
            if gate is not None:
                wheelhouse, err = _resolve_wheelhouse()
                if err is not None and os.environ.get("AUTOFIX_WHEELHOUSE", "").strip():
                    return failure_result(
                        self.name,
                        status=ScannerStatus.FAILED,
                        error=err,
                        reason="invalid-wheelhouse",
                        version=self.version,
                        command=command,
                    )
                return failure_result(
                    self.name,
                    status=ScannerStatus.SKIPPED,
                    error=gate,
                    reason="network-disabled",
                    version=self.version,
                    command=command,
                )
        if not self.is_available():
            msg = f"{self.name} executable not found"
            return failure_result(
                self.name,
                status=ScannerStatus.NOT_INSTALLED,
                error=msg,
                reason=msg,
                command=command or [self.pip_audit_bin],
            )

        cwd = Path(repo_path)
        findings: list[dict[str, Any]] = []
        raw_chunks: list[str] = []
        stderr_chunks: list[str] = []
        duration = 0.0
        saw_findings_exit = False
        all_commands: list[list[str]] = []

        for manifest in manifests:
            audit_command = self.scan_command(manifest)
            all_commands.append(audit_command)
            res = _run(self.broker, audit_command, cwd, timeout)
            duration += res.duration_seconds or 0.0
            raw_chunks.append(f"### {manifest}\n{res.stdout or ''}")
            if res.stderr:
                stderr_chunks.append(f"### {manifest}\n{res.stderr}")
            if res.timed_out:
                return failure_result(
                    self.name,
                    status=ScannerStatus.TIMED_OUT,
                    error=f"pip-audit exceeded the {timeout}s budget on {manifest}",
                    reason="timeout",
                    version=self.version,
                    duration_seconds=duration,
                    exit_code=res.exit_code,
                    command=all_commands[-1],
                    raw_stdout="\n".join(raw_chunks),
                    raw_stderr="\n".join(stderr_chunks),
                )
            if res.exit_code not in (0, 1):
                return failure_result(
                    self.name,
                    status=ScannerStatus.FAILED,
                    error=(
                        f"pip-audit failed on {manifest}: "
                        f"{first_line(res.stderr) or first_line(res.stdout) or f'exit {res.exit_code}'}"
                    ),
                    reason="nonzero-exit",
                    version=self.version,
                    duration_seconds=duration,
                    exit_code=res.exit_code,
                    command=all_commands[-1],
                    raw_stdout="\n".join(raw_chunks),
                    raw_stderr="\n".join(stderr_chunks),
                )
            if res.exit_code == 1:
                saw_findings_exit = True
            try:
                findings.extend(self.parse_output(res.stdout or "", repo_path, manifest))
            except (json.JSONDecodeError, ValueError) as exc:
                return failure_result(
                    self.name,
                    status=ScannerStatus.FAILED,
                    error=f"unparsable pip-audit JSON output for {manifest}: {exc}",
                    reason="malformed-output",
                    version=self.version,
                    duration_seconds=duration,
                    exit_code=res.exit_code,
                    command=all_commands[-1],
                    raw_stdout="\n".join(raw_chunks),
                    raw_stderr="\n".join(stderr_chunks),
                )

        # De-duplicate advisories that the tool reports more than once.
        deduped: dict[tuple[str, str, str, str], dict[str, Any]] = {}
        for finding in findings:
            key = (
                finding.get("file_path") or "",
                str(finding.get("symbol") or ""),
                str(finding.get("rule_id") or ""),
                str((finding.get("evidence") or {}).get("installed_version") or ""),
            )
            deduped.setdefault(key, finding)
        unique = list(deduped.values())
        return ScannerResult(
            scanner_name=self.name,
            scanner_version=self.version,
            status=ScannerStatus.COMPLETED.value,
            findings=unique,
            duration_seconds=duration,
            exit_code=1 if saw_findings_exit else 0,
            command=all_commands[0] if all_commands else command,
            raw_stdout="\n".join(raw_chunks),
            raw_stderr="\n".join(stderr_chunks),
            parser_version=PARSER_CONTRACT_VERSION,
            capabilities=SPEC.capabilities,
        )


PipAuditScanner = PipAuditAdapter
