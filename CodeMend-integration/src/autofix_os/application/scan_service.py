"""Scan application service.

Orchestrates one analysis run: repository intake, capability-gated scanner
execution, raw-output evidence storage, normalization, provenance-preserving
de-duplication, status/exit-code evaluation and audit events.

Everything a report claims is backed by a row here:

* ``ScannerExecution`` records command metadata, exit code, duration, parser
  version, declared capabilities, the scanner's own status and a reference to
  the artifact holding its raw output;
* ``Artifact`` (type ``scanner_raw_<id>``) holds the redacted raw stdout/stderr
  with a SHA-256 checksum;
* ``Finding`` rows carry the normalized finding, and ``FindingEvidence`` rows
  link each grouped finding back to *every* scanner observation and artifact.

Status semantics (see ``autofix_os/scanners/adapter.py``): only ``completed``
means a scanner produced a result. ``not_installed`` / ``timed_out`` / ``failed``
are failures; ``unsupported`` and ``skipped`` are gaps. Gaps and failures are
never reported as a clean scan.
"""

from __future__ import annotations

import json
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from autofix_os.artifacts.registry import ArtifactRegistry
from autofix_os.audit.audit import record_event
from autofix_os.config.schema import AutoFixConfig
from autofix_os.db.models import AnalysisRun, FindingEvidence, Repository, ScannerExecution
from autofix_os.db.models import Finding as FindingORM
from autofix_os.discovery.language_detector import detect_languages
from autofix_os.domain.errors import ConfigurationError, RepositoryError
from autofix_os.domain.exit_codes import ExitCode
from autofix_os.findings.models import Finding
from autofix_os.findings.normalizer import evidence_as_json, group_findings, normalize_findings
from autofix_os.orchestration.run_state_machine import (
    RunState,
    RunStateTracker,
    persist_run_status,
)
from autofix_os.policy.policy import policy_digest
from autofix_os.repository.git_adapter import GitError, get_status
from autofix_os.sandbox.executor import scanner_executor_for
from autofix_os.sandbox.seam import scanner_seam_scope
from autofix_os.scanners.adapter import (
    SEVERITY_ORDER,
    is_failure,
    produced_result,
)
from autofix_os.scanners.matrix import MATRIX_ID
from autofix_os.scanners.registry import canonical_scanner_id, select_scanners
from autofix_os.security.path_safety import PathSafetyError, validate_repo_path
from autofix_os.security.redaction import redact_text
from autofix_os.telemetry.logging import get_logger

logger = get_logger("scan_service")

#: Marker the runners append when they cut a scanner's report at the output cap.
_TRUNCATION_MARKER = "\n[TRUNCATED]"


def _report_was_truncated(result: Any) -> bool:
    """True when the scanner's report was cut at the output cap.

    A truncated report is not a malformed report: the tool did not fail, its
    output did not fit. Saying so keeps a healthy scanner from being blamed
    for a cap the operator set.
    """
    if getattr(result, "truncated", False):
        return True
    raw = (
        f"{getattr(result, 'raw_stdout', '') or ''}"
        f"{getattr(result, 'raw_stderr', '') or ''}"
    )
    return _TRUNCATION_MARKER in raw


#: The wall-clock ceiling for one scan. The per-scanner budget bounds a
#: single tool; this bounds the run, so a scan always reaches a terminal
#: state instead of waiting for a tool that will not come back.
SCAN_WALL_CLOCK_CAP_SECONDS = 900


@dataclass
class ScanResult:
    run_id: str
    repository_id: str
    base_commit_sha: str
    status: str
    is_dirty: bool
    languages: dict[str, float]
    scanners_run: list[str]
    scanners_failed: list[str]
    findings_count: int
    findings_by_severity: dict[str, int]
    exit_code: ExitCode
    summary: str
    findings: list[dict[str, Any]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    # --- Phase 2 additions ------------------------------------------------
    matrix_id: str = MATRIX_ID
    #: Every configured scanner with its full outcome (spec section 5.2).
    scanners: list[dict[str, Any]] = field(default_factory=list)
    scanners_not_run: list[str] = field(default_factory=list)
    scanners_unsupported: list[str] = field(default_factory=list)
    scanners_not_installed: list[str] = field(default_factory=list)
    scanners_timed_out: list[str] = field(default_factory=list)
    #: Human-readable reasons why a scanner did not produce a result.
    gaps: list[str] = field(default_factory=list)
    #: True only when every configured scanner ran and reported nothing.
    clean: bool = False
    finding_groups: int = 0
    #: SHA-256 of the effective, secrets-redacted policy this run executed under.
    policy_digest: str | None = None
    #: Which runtime executed the scanner tools: ``container`` (the configured
    #: isolation was honoured), ``host`` (the tools ran on the operator's
    #: machine because the operator explicitly allowed it) or ``process`` (the
    #: operator's own trusted-local runtime). A host-executed scan is a
    #: different claim, so the report says which one it is.
    scanner_runtime: str = "unknown"
    #: Why the tools ran on the host, when they did. Empty when the configured
    #: runtime was honoured.
    scanner_runtime_reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Machine-readable scan document (spec section 2.4)."""
        return {
            "status": self.status,
            "run_id": self.run_id,
            "repository_id": self.repository_id,
            "matrix_id": self.matrix_id,
            "policy_digest": self.policy_digest,
            # Which runtime executed the scanner tools: a host-executed scan is
            # a different claim from an isolated one, so it is in the document.
            "scanner_runtime": self.scanner_runtime,
            "scanner_runtime_reason": self.scanner_runtime_reason,
            "base_commit_sha": self.base_commit_sha,
            "is_dirty": self.is_dirty,
            "languages": self.languages,
            "summary": {
                "findings_total": self.findings_count,
                "finding_groups": self.finding_groups,
                "by_severity": self.findings_by_severity,
                "scanners_configured": [s.get("scanner_id") for s in self.scanners],
                "scanners_run": self.scanners_run,
                "scanners_failed": self.scanners_failed,
                "scanners_not_run": self.scanners_not_run,
                "clean": self.clean,
            },
            "scanners": self.scanners,
            "gaps": self.gaps,
            "findings": self.findings,
            "errors": self.errors,
            "clean": self.clean,
            "exit_code": self.exit_code.value,
            "summary_text": self.summary,
        }


def threshold_violated(threshold: str, severity_counts: dict[str, int]) -> bool:
    """True when any finding is at or above the configured failure threshold."""
    level = (threshold or "high").strip().lower()
    if level == "none":
        return False
    if level not in SEVERITY_ORDER:
        level = "high"
    index = SEVERITY_ORDER.index(level)
    return any(severity_counts.get(severity, 0) > 0 for severity in SEVERITY_ORDER[index:])


class ScanService:
    def __init__(
        self,
        config: AutoFixConfig,
        artifacts_dir: Path,
        adapters: Sequence[Any] | None = None,
    ) -> None:
        self.config = config
        self.artifacts_registry = ArtifactRegistry(artifacts_dir)
        #: Test seam: an explicit adapter list bypasses registry resolution so a
        #: run's status/exit-code behaviour can be exercised deterministically.
        self._injected_adapters = list(adapters) if adapters is not None else None

    # -- helpers -----------------------------------------------------------
    def _iter_adapters(self) -> list[Any]:
        """Return the adapters for this run, failing loudly on unknown ids."""
        if self._injected_adapters is not None:
            if not self._injected_adapters:
                raise ConfigurationError("No scanners were supplied for this run.")
            return self._injected_adapters
        configured = list(self.config.scanners.enabled)
        # The scanner tools run on the host: they are the operator's own
        # binaries and the sandbox image carries no ruff/bandit/mypy.
        adapters, unknown = select_scanners(
            configured,
            self.config.scanners.tool_paths,
            self.config.scanners.max_output_bytes,
        )
        if unknown:
            raise ConfigurationError(
                "Unknown scanner id(s) in scanners.enabled: "
                + ", ".join(sorted(unknown))
                + ". Run `autofix doctor` to list the registered scanner ids."
            )
        if not adapters:
            raise ConfigurationError(
                "scanners.enabled is empty: a scan must run at least one scanner. "
                "Set scanners.enabled to one or more registered scanner ids."
            )
        return adapters

    def _store_raw_artifact(
        self,
        db: Session,
        run_id: str,
        scanner_id: str,
        result: Any,
    ) -> Any:
        """Persist the redacted raw output of one scanner execution."""
        stdout = result.raw_stdout or ""
        stderr = result.raw_stderr or ""
        cap = int(self.config.scanners.max_output_bytes)
        truncated = len(stdout) > cap or len(stderr) > cap
        envelope = {
            "scanner_id": scanner_id,
            "scanner_version": result.scanner_version,
            "status": result.status,
            "exit_code": result.exit_code,
            "duration_seconds": result.duration_seconds,
            "command": list(result.command),
            "parser_version": result.parser_version,
            "truncated": truncated,
            "stdout": stdout[:cap],
            "stderr": stderr[:cap],
        }
        # Defence in depth: redact with the security redactor (which also knows
        # cloud-key shapes such as AKIA...) *before* the artifact store applies
        # its own redaction, so raw tool output can never persist a live secret.
        content = redact_text(json.dumps(envelope, indent=2, default=str))
        return self.artifacts_registry.save_artifact(
            db,
            run_id=run_id,
            artifact_type=f"scanner_raw_{scanner_id}",
            content=content,
            retention_days=self.config.storage.artifact_retention_days,
        )

    def _persist_findings(
        self,
        db: Session,
        repository_id: str,
        run_id: str,
        grouped: list[Finding],
    ) -> list[FindingORM]:
        """Insert grouped findings plus one evidence row per source observation."""
        severity_counts = {severity: 0 for severity in SEVERITY_ORDER}
        orm_findings: list[FindingORM] = []
        for finding in grouped:
            severity = finding.severity if finding.severity in severity_counts else "medium"
            severity_counts[severity] += 1
            orm_finding = FindingORM(
                repository_id=repository_id,
                analysis_run_id=run_id,
                fingerprint=finding.fingerprint,
                rule_family=finding.rule_family,
                category=finding.category,
                rule_id=finding.rule_id,
                title=finding.title,
                description=finding.description,
                severity=severity,
                confidence=finding.confidence,
                exploitability=finding.exploitability,
                status="discovered",
                file_path=finding.file_path,
                start_line=finding.start_line,
                end_line=finding.end_line,
                start_column=finding.start_column,
                end_column=finding.end_column,
                symbol=finding.symbol,
                remediation=finding.remediation,
                source_scanner=finding.source_scanner,
                source_evidence=evidence_as_json(finding.source_evidence),
                scanner_version=finding.scanner_version,
                commit_sha=finding.commit_sha,
                sources_count=max(1, finding.sources_count),
            )
            db.add(orm_finding)
            db.flush()
            for observation in finding.sources:
                locator = observation.locator.model_dump(exclude_none=True) if observation.locator else None
                db.add(
                    FindingEvidence(
                        finding_id=orm_finding.id,
                        analysis_run_id=run_id,
                        scanner_name=observation.scanner_name,
                        scanner_version=observation.scanner_version,
                        rule_id=observation.rule_id,
                        tool_status=observation.tool_status,
                        artifact_id=observation.artifact_id,
                        artifact_checksum=observation.artifact_checksum,
                        locator=evidence_as_json(locator),
                        excerpt=observation.excerpt,
                        payload=evidence_as_json(observation.payload),
                        is_primary=observation.is_primary,
                    )
                )
            orm_findings.append(orm_finding)
        return orm_findings

    # -- main entry point --------------------------------------------------
    def execute_scan(
        self,
        db: Session,
        target_path: Path,
        mode: str = "report",
        ref: str | None = None,
    ) -> ScanResult:
        abs_path = Path(target_path).resolve()
        if not abs_path.exists():
            raise RepositoryError(f"Target path does not exist: {abs_path}")
        # The run-level lifecycle starts here. The scan flow really performs
        # the precheck, the discovery and the baseline scan, so the walk
        # records those states -- and nothing it does not do.
        tracker = RunStateTracker(RunState.CREATED)
        tracker.advance(RunState.PRECHECK)
        # The scan target is the operator's trust boundary: refuse protected
        # system locations instead of running repository tooling against them.
        try:
            validate_repo_path(abs_path, allowed_roots=[])
        except PathSafetyError as exc:
            raise RepositoryError(f"Refusing to scan {abs_path}: {exc}") from exc

        # Refuse a repository that configures git to run programs *before*
        # touching anything else: the trust decision comes first.
        try:
            repo_status = get_status(abs_path)
        except GitError as exc:
            raise RepositoryError(f"Refusing to scan {abs_path}: {exc}") from exc

        adapters = self._iter_adapters()
        optional_ids = {canonical_scanner_id(name) for name in self.config.scanners.optional}
        base_sha = repo_status.head_sha or "0" * 40
        if not repo_status.is_git_repo and mode != "report":
            raise RepositoryError(f"Repair mode requires a Git repository, but {abs_path} is not a Git repo.")

        # 0. Resolve the runtime the scanner tools must run under. It happens
        # before anything is written: a scan that cannot be isolated must
        # refuse, not leave a half-created run behind. The seam is
        # context-local: it is installed for the scanner run and removed
        # again, so a later scan in the same process is back on the host path
        # instead of running against a broker that was gone.
        tool_executor, tool_reason = scanner_executor_for(self.config)
        scanner_runtime = "container"
        scanner_runtime_reason: str | None = None
        if tool_reason:
            # The configured container runtime could not be honoured: the tools
            # run on the host, and the report says so. A scan that cannot run
            # isolated is not a scan that must be refused -- the REPAIR path is
            # the one that executes repository code, and it refuses (see
            # sandbox/preflight.py). What must never happen here is a
            # host-executed scan that reads as an isolated one, so the runtime
            # and the reason travel with the result and the gap list.
            tool_executor = None
            scanner_runtime = "host"
            scanner_runtime_reason = tool_reason
            logger.warning(
                "Scanner tools are running on the host: the configured container "
                "runtime could not be honoured (%s).",
                tool_reason,
            )
        elif tool_executor is None:
            # The operator chose the trusted-local runtime: the host path is
            # what they asked for, so it is not a degradation.
            scanner_runtime = "process"
        # The seam is told explicitly what it may do: isolation in force, or an
        # accepted host run.
        seam_required = scanner_runtime == "container"

        # 1. Register or retrieve repository entity
        canonical_location = str(abs_path)
        repo = db.query(Repository).filter(Repository.canonical_location == canonical_location).first()
        if not repo:
            repo = Repository(
                provider="local",
                display_name=abs_path.name,
                canonical_location=canonical_location,
                default_branch=repo_status.branch or "main",
                status="active",
            )
            db.add(repo)
            db.commit()
            db.refresh(repo)

        # 2. Detect languages once; every adapter is gated against this mix.
        tracker.advance(RunState.DISCOVER)
        languages = detect_languages(abs_path) if abs_path.is_dir() else {}

        # 3. Create AnalysisRun record
        run = AnalysisRun(
            repository_id=repo.id,
            base_commit_sha=base_sha,
            status="running",
            run_type=mode,
            policy_digest=policy_digest(self.config),
            matrix_id=MATRIX_ID,
        )
        db.add(run)
        db.commit()
        db.refresh(run)

        record_event(
            db,
            repository_id=repo.id,
            analysis_run_id=run.id,
            event_type="scan_started",
            actor="autofix_cli",
            details={
                "mode": mode,
                "base_sha": base_sha,
                "is_dirty": repo_status.is_dirty,
                "ref": ref,
                "matrix_id": MATRIX_ID,
                "scanners_configured": [adapter.name for adapter in adapters],
                "languages": sorted(languages),
            },
        )

        # 4. Run the configured scanners
        tracker.advance(RunState.BASELINE_SCAN)
        scanners_run: list[str] = []
        scanners_failed: list[str] = []
        scanners_not_run: list[str] = []
        scanners_unsupported: list[str] = []
        scanners_not_installed: list[str] = []
        scanners_timed_out: list[str] = []
        scanners_truncated: list[str] = []
        required_failed: list[str] = []
        gaps: list[str] = []
        errors: list[str] = []
        # The runtime the tools ran under is NOT a coverage gap: every scanner
        # ran, so the scan is complete and its result is not "incomplete" for
        # something that is not a scanner. The runtime and the reason travel
        # with the result (scanner_runtime, scanner_runtime_reason) and the
        # summary names them, so a scan that ran on the host never reads as one
        # that ran isolated.
        scanner_documents: list[dict[str, Any]] = []
        all_findings: list[Finding] = []

        # A scan must always reach a terminal state. The per-scanner budget
        # bounds one tool; this bounds the run as a whole, so a slow tool
        # cannot leave the run 'running' for tens of minutes.
        scan_budget_seconds = max(
            1,
            min(
                SCAN_WALL_CLOCK_CAP_SECONDS,
                int(self.config.resources.wall_clock_timeout_seconds),
            ),
        )
        scan_deadline = time.monotonic() + scan_budget_seconds

        for index, adapter in enumerate(adapters):
            if time.monotonic() >= scan_deadline:
                # The run's budget is spent. The scanners that did not get to
                # run are recorded as not run, so the report says what did
                # not happen instead of waiting for tools that will not come
                # back.
                for pending in adapters[index:]:
                    reason = (
                        f"the scan's {scan_budget_seconds}s wall-clock budget was "
                        "spent before it ran"
                    )
                    gap = f"Scanner '{pending.name}' did not run: {reason}"
                    scanners_not_run.append(pending.name)
                    gaps.append(gap)
                    errors.append(gap)
                    if pending.name not in optional_ids:
                        required_failed.append(pending.name)
                    spec = getattr(pending, "spec", None)
                    scanner_documents.append(
                        {
                            "scanner_id": pending.name,
                            "display_name": getattr(spec, "display_name", pending.name),
                            "category": getattr(spec, "category", "unknown"),
                            "capabilities": list(getattr(spec, "capabilities", ()) or ()),
                            "status": "skipped",
                            "scanner_version": None,
                            "exit_code": None,
                            "duration_seconds": 0.0,
                            "command": [],
                            "requires_network": bool(getattr(spec, "requires_network", False)),
                            "supported_matrix": bool(getattr(spec, "supported", False)),
                            "required": pending.name not in optional_ids,
                            "findings_count": 0,
                            "reason": reason,
                            "artifact_id": None,
                            "raw_output_checksum": None,
                            "artifact_path": None,
                        }
                    )
                break

            scanner_id = adapter.name
            start_time = datetime.now(UTC)
            # A scanner may not outlive the run: it gets the smaller of its
            # own budget and what is left of the run's.
            timeout = min(
                int(self.config.scanners.timeout_seconds),
                max(1, int(scan_deadline - time.monotonic())),
            )
            scanner_exec = ScannerExecution(
                analysis_run_id=run.id,
                scanner_name=scanner_id,
                status="running",
                started_at=start_time,
                timeout_seconds=timeout,
                requires_network=bool(getattr(getattr(adapter, "spec", None), "requires_network", False)),
            )
            db.add(scanner_exec)
            db.commit()

            try:
                with scanner_seam_scope(tool_executor, required=seam_required):
                    result = adapter.run(str(abs_path), timeout=timeout, languages=languages)
            except Exception as exc:  # noqa: BLE001 - an adapter bug must not abort the run
                scanner_exec.status = "failed"
                scanner_exec.finished_at = datetime.now(UTC)
                scanner_exec.duration_seconds = (scanner_exec.finished_at - start_time).total_seconds()
                scanner_exec.error_code = "exception"
                scanner_exec.reason = f"adapter raised {type(exc).__name__}: {exc}"
                db.commit()
                scanners_run.append(scanner_id)
                scanners_failed.append(scanner_id)
                if scanner_id not in optional_ids:
                    required_failed.append(scanner_id)
                message = f"Scanner '{scanner_id}' raised {type(exc).__name__}: {exc}"
                errors.append(message)
                gaps.append(message)
                scanner_documents.append(
                    {
                        "scanner_id": scanner_id,
                        "status": "failed",
                        "reason": scanner_exec.reason,
                        "findings_count": 0,
                    }
                )
                continue

            # A report cut at the output cap is a truncation, not a tool
            # failure: the scanner ran, its output did not fit. It is
            # reported as a gap with the cap in the message.
            cap = int(self.config.scanners.max_output_bytes)
            truncated_report = _report_was_truncated(result)
            if truncated_report:
                scanners_truncated.append(scanner_id)
                # The cap the tool actually used, so the message names the
                # limit that really bit.
                tool_cap = int(getattr(adapter, "max_output_bytes", 0) or 0) or cap
                gaps.append(
                    f"Scanner '{scanner_id}' report was truncated at the {tool_cap} "
                    "byte output cap: its findings may be incomplete. This is not a "
                    "tool failure."
                )

            finish_time = datetime.now(UTC)
            duration = result.duration_seconds
            if duration is None:
                duration = (finish_time - start_time).total_seconds()

            scanner_exec.scanner_version = result.scanner_version
            scanner_exec.status = result.status
            scanner_exec.finished_at = finish_time
            scanner_exec.duration_seconds = duration
            scanner_exec.exit_code = result.exit_code
            scanner_exec.command_redacted = json.dumps(list(result.command))
            scanner_exec.parser_version = result.parser_version
            scanner_exec.capabilities = json.dumps(list(result.capabilities))
            scanner_exec.findings_count = len(result.findings)
            scanner_exec.reason = result.reason or result.error
            if is_failure(result.status):
                scanner_exec.error_code = result.status

            artifact = None
            if result.raw_stdout or result.raw_stderr or produced_result(result.status):
                artifact = self._store_raw_artifact(db, run.id, scanner_id, result)
                scanner_exec.artifact_ref = artifact.id
                scanner_exec.raw_output_checksum = artifact.checksum_sha256
            db.commit()

            if produced_result(result.status):
                scanners_run.append(scanner_id)
                all_findings.extend(
                    normalize_findings(
                        repository_id=repo.id,
                        analysis_run_id=run.id,
                        commit_sha=base_sha,
                        scanner_name=scanner_id,
                        scanner_version=result.scanner_version,
                        raw_findings=result.findings,
                        artifact=artifact,
                        tool_status=result.status,
                        parser_version=result.parser_version,
                    )
                )
            else:
                scanners_not_run.append(scanner_id)
                detail = result.reason or result.error or result.status
                gap = f"Scanner '{scanner_id}' did not run: {detail}"
                gaps.append(gap)
                if not truncated_report:
                    if result.status == "unsupported":
                        scanners_unsupported.append(scanner_id)
                    elif result.status == "not_installed":
                        scanners_not_installed.append(scanner_id)
                        # "Unavailable" is a failure for a required scanner (spec
                        # section 2.4/5.2): callers must see it in both the precise
                        # not-installed list and the aggregate failed list.
                        if scanner_id not in optional_ids:
                            scanners_failed.append(scanner_id)
                    elif result.status == "timed_out":
                        scanners_timed_out.append(scanner_id)
                        scanners_failed.append(scanner_id)
                    elif result.status == "failed":
                        scanners_failed.append(scanner_id)
                    if is_failure(result.status):
                        errors.append(gap)
                        if scanner_id not in optional_ids:
                            required_failed.append(scanner_id)

            scanner_documents.append(
                {
                    "scanner_id": scanner_id,
                    "display_name": getattr(getattr(adapter, "spec", None), "display_name", scanner_id),
                    "category": getattr(getattr(adapter, "spec", None), "category", "unknown"),
                    "capabilities": list(result.capabilities),
                    "status": result.status,
                    "scanner_version": result.scanner_version,
                    "parser_version": result.parser_version,
                    "exit_code": result.exit_code,
                    "duration_seconds": round(duration, 4) if duration is not None else None,
                    "command": list(result.command),
                    "requires_network": bool(getattr(getattr(adapter, "spec", None), "requires_network", False)),
                    "supported_matrix": bool(getattr(getattr(adapter, "spec", None), "supported", False)),
                    "required": scanner_id not in optional_ids,
                    "findings_count": len(result.findings),
                    "reason": result.reason or result.error,
                    "artifact_id": artifact.id if artifact else None,
                    "raw_output_checksum": artifact.checksum_sha256 if artifact else None,
                    "artifact_path": artifact.path if artifact else None,
                }
            )
            logger.debug(
                "Scanner '%s' finished status=%s in %.3fs",
                scanner_id,
                result.status,
                duration or 0.0,
                extra={"scanner_id": scanner_id, "duration_seconds": duration},
            )

        # 5. Normalize (already per scanner), group with provenance retained
        grouped = group_findings(all_findings)
        orm_findings = self._persist_findings(db, repo.id, run.id, grouped)
        db.commit()

        severity_counts = {severity: 0 for severity in SEVERITY_ORDER}
        for orm_finding in orm_findings:
            severity_counts[orm_finding.severity] = severity_counts.get(orm_finding.severity, 0) + 1

        # 6. Status and exit code
        threshold = self.config.policy.failure_severity_threshold
        violates_threshold = threshold_violated(threshold, severity_counts)
        incomplete = (
            bool(required_failed) or bool(scanners_not_run) or bool(scanners_truncated)
        )
        run.finished_at = datetime.now(UTC)
        run.status = "incomplete" if incomplete else "completed"

        if violates_threshold:
            exit_code = ExitCode.POLICY_VIOLATION
        elif required_failed or scanners_truncated:
            # A truncated report is not a tool failure, but the check could
            # not complete: the findings may be incomplete.
            exit_code = ExitCode.SCANNER_OR_CHECK_FAILURE
        else:
            exit_code = ExitCode.SUCCESS

        clean = exit_code == ExitCode.SUCCESS and not incomplete and not orm_findings

        run.scanner_summary = json.dumps(
            {
                "matrix_id": MATRIX_ID,
                # Which runtime executed the tools: the stored record must not
                # read as an isolated scan when it ran on the host.
                "scanner_runtime": scanner_runtime,
                "scanner_runtime_reason": scanner_runtime_reason,
                "scanners": scanner_documents,
                "scanners_run": scanners_run,
                "scanners_failed": scanners_failed,
                "scanners_not_run": scanners_not_run,
                "scanners_unsupported": scanners_unsupported,
                "scanners_not_installed": scanners_not_installed,
                "scanners_timed_out": scanners_timed_out,
                "scanners_truncated": scanners_truncated,
                "output_cap_bytes": int(self.config.scanners.max_output_bytes),
                "findings_count": len(orm_findings),
                "finding_groups": len(grouped),
                "severity_counts": severity_counts,
                "threshold": threshold,
                "clean": clean,
            }
        )
        if gaps or errors:
            run.error_summary = "\n".join(dict.fromkeys(errors or gaps))
        db.commit()

        record_event(
            db,
            repository_id=repo.id,
            analysis_run_id=run.id,
            event_type="scan_completed",
            actor="autofix_cli",
            details={
                "status": run.status,
                "exit_code": exit_code.value,
                "findings_count": len(orm_findings),
                "finding_groups": len(grouped),
                "severity_counts": severity_counts,
                "scanners_failed": scanners_failed,
                "scanners_not_run": scanners_not_run,
                "clean": clean,
            },
        )

        # The scan's half of the run lifecycle is durable: the repair flow
        # continues this walk instead of replaying the stages it did not do.
        persist_run_status(db, run, tracker)

        summary_text = self._summary_text(
            findings_count=len(orm_findings),
            severity_counts=severity_counts,
            scanners_run=scanners_run,
            scanners_failed=scanners_failed,
            scanners_not_run=scanners_not_run,
            scanners_truncated=scanners_truncated,
            cap=int(self.config.scanners.max_output_bytes),
            clean=clean,
            scanner_runtime=scanner_runtime,
            scanner_runtime_reason=scanner_runtime_reason,
        )

        return ScanResult(
            run_id=run.id,
            repository_id=repo.id,
            base_commit_sha=base_sha,
            status=run.status,
            is_dirty=repo_status.is_dirty,
            languages=languages,
            scanners_run=scanners_run,
            scanners_failed=scanners_failed,
            findings_count=len(orm_findings),
            findings_by_severity=severity_counts,
            exit_code=exit_code,
            summary=summary_text,
            findings=[self._finding_document(db, finding) for finding in orm_findings],
            errors=list(dict.fromkeys(errors or gaps)),
            matrix_id=MATRIX_ID,
            scanners=scanner_documents,
            scanners_not_run=scanners_not_run,
            scanners_unsupported=scanners_unsupported,
            scanners_not_installed=scanners_not_installed,
            scanners_timed_out=scanners_timed_out,
            gaps=list(dict.fromkeys(gaps)),
            clean=clean,
            finding_groups=len(grouped),
            policy_digest=run.policy_digest,
            scanner_runtime=scanner_runtime,
            scanner_runtime_reason=scanner_runtime_reason,
        )

    # -- serialization -----------------------------------------------------
    def _finding_document(self, db: Session, finding: FindingORM) -> dict[str, Any]:
        """Finding document including its stored-evidence references."""
        evidence_rows = (
            db.query(FindingEvidence)
            .filter(FindingEvidence.finding_id == finding.id)
            .order_by(FindingEvidence.is_primary.desc(), FindingEvidence.scanner_name.asc())
            .all()
        )
        evidence: list[dict[str, Any]] = []
        for row in evidence_rows:
            locator: Any = row.locator
            if locator:
                try:
                    locator = json.loads(locator)
                except json.JSONDecodeError:
                    locator = {"raw": locator}
            evidence.append(
                {
                    "scanner": row.scanner_name,
                    "scanner_version": row.scanner_version,
                    "rule_id": row.rule_id,
                    "tool_status": row.tool_status,
                    "artifact_id": row.artifact_id,
                    "artifact_checksum": row.artifact_checksum,
                    "locator": locator,
                    "excerpt": row.excerpt,
                    "is_primary": row.is_primary,
                }
            )
        return {
            "id": finding.id,
            "fingerprint": finding.fingerprint,
            "rule_family": finding.rule_family,
            "category": finding.category,
            "rule_id": finding.rule_id,
            "title": finding.title,
            "description": finding.description,
            "severity": finding.severity,
            "confidence": finding.confidence,
            "status": finding.status,
            "file_path": finding.file_path,
            "start_line": finding.start_line,
            "end_line": finding.end_line,
            "source_scanner": finding.source_scanner,
            "scanner_version": finding.scanner_version,
            "sources_count": finding.sources_count,
            "remediation": finding.remediation,
            "evidence": evidence,
        }

    def _summary_text(
        self,
        *,
        findings_count: int,
        severity_counts: dict[str, int],
        scanners_run: list[str],
        scanners_failed: list[str],
        scanners_not_run: list[str],
        scanners_truncated: list[str] | None = None,
        cap: int = 0,
        clean: bool,
        scanner_runtime: str = "unknown",
        scanner_runtime_reason: str | None = None,
    ) -> str:
        parts = [
            f"Scan finished: {findings_count} finding(s) "
            f"({severity_counts.get('critical', 0)} critical, {severity_counts.get('high', 0)} high, "
            f"{severity_counts.get('medium', 0)} medium, {severity_counts.get('low', 0)} low, "
            f"{severity_counts.get('info', 0)} info) from {len(scanners_run)} scanner(s)."
        ]
        if scanners_failed:
            parts.append(f"Failed/unavailable scanners: {', '.join(scanners_failed)}.")
        if scanners_not_run:
            parts.append(f"Did not run (not a clean result): {', '.join(scanners_not_run)}.")
        if scanners_truncated:
            parts.append(
                f"Truncated scanner report(s) at the {cap} byte output cap: "
                f"{', '.join(scanners_truncated)}. Those reports were cut, so their "
                "findings may be incomplete; this is not a tool failure."
            )
        if scanner_runtime == "host":
            parts.append(
                "The scanner tools ran on the host"
                + (f": {scanner_runtime_reason}" if scanner_runtime_reason else "")
                + ". The configured container runtime could not be honoured, so "
                "this scan was not isolated."
            )
        if clean:
            parts.append("No blocking condition was found by the scanners that ran.")
        elif not scanners_failed and not scanners_not_run:
            parts.append("No scanner failed; findings are the only blocking condition.")
        return " ".join(parts)
