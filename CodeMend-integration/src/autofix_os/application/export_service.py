"""Export application service: unified patches and reports in text, JSON, and SARIF v2.1.0.

Every claim a report makes is traceable: findings carry the artifact id and
SHA-256 checksum of the stored (redacted) raw scanner output, and the
verification result is recomputed from disk through
``ArtifactRegistry.resolve_evidence`` when that resolver is available.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from autofix_os.application.query_service import QueryService, parse_scanner_summary
from autofix_os.artifacts.registry import ArtifactRegistry, compute_sha256
from autofix_os.db.models import (
    Artifact,
    AuditEvent,
    FindingEvidence,
    RepairAttempt,
    Repository,
    VerificationCheck,
)
from autofix_os.db.models import Finding as FindingORM
from autofix_os.domain.errors import AutoFixError
from autofix_os.domain.exit_codes import ExitCode
from autofix_os.scanners.adapter import severity_rank
from autofix_os.telemetry.logging import sanitize_terminal_string

TOOL_VERSION = "0.1.0"
TOOL_URI = "https://github.com/KUNDURUHIMANEESHREDDY/CodeMend"
SARIF_SCHEMA = (
    "https://raw.githubusercontent.com/oasis-tcs/sarif-spec/master/"
    "Schemata/sarif-schema-2.1.0.json"
)

#: Scanner statuses that mean "the tool did not produce a result".
SCANNER_DID_NOT_RUN = frozenset({"not_installed", "unsupported", "skipped", "timed_out", "failed"})

#: SARIF result level per AutoFix severity.
SEVERITY_TO_SARIF_LEVEL: dict[str, str] = {
    "critical": "error",
    "high": "error",
    "medium": "warning",
    "low": "note",
    "info": "note",
}

_EXCERPT_LIMIT = 512


# ---------------------------------------------------------------------------
# small typed helpers (the persisted summary is untyped JSON)
# ---------------------------------------------------------------------------
def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _parse_locator(raw: Any) -> Any:
    if isinstance(raw, str) and raw:
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return {"raw": raw}
        return parsed
    return raw


def _sorted_scanners(summary: dict[str, Any]) -> list[dict[str, Any]]:
    documents = [_as_dict(item) for item in _as_list(summary.get("scanners"))]
    return sorted(documents, key=lambda item: str(item.get("scanner_id") or ""))


def _sorted_findings(findings: list[FindingORM]) -> list[FindingORM]:
    return sorted(
        findings,
        key=lambda f: (
            -severity_rank(f.severity),
            f.file_path or "",
            f.start_line or 0,
            f.rule_id,
            f.id,
        ),
    )


def gaps_from_summary(summary: dict[str, Any]) -> list[str]:
    """Human-readable gaps for every scanner that did not produce a result.

    Only ``completed`` means the tool ran; every other declared status is a gap
    and must never be reported as a pass.
    """
    gaps: list[str] = []
    for scanner in _sorted_scanners(summary):
        status = str(scanner.get("status") or "")
        if status == "completed":
            continue
        scanner_id = scanner.get("scanner_id")
        reason = scanner.get("reason") or status or "did not run"
        gaps.append(f"Scanner '{scanner_id}' did not run: {reason}")
    return gaps


def severity_counts(summary: dict[str, Any]) -> dict[str, int]:
    counts = _as_dict(summary.get("severity_counts"))
    return {str(key): int(value) for key, value in counts.items() if isinstance(value, (int, float))}


# ---------------------------------------------------------------------------
# evidence resolution
# ---------------------------------------------------------------------------
def _fallback_evidence(db: Session, artifact_id: str | None) -> dict[str, Any]:
    """Local resolver used until/unless ``ArtifactRegistry.resolve_evidence`` lands."""
    document: dict[str, Any] = {
        "artifact_id": artifact_id,
        "verified": False,
        "checksum_expected": None,
        "checksum_actual": None,
        "size_bytes": None,
        "artifact_type": None,
        "redaction_state": None,
        "excerpt": None,
        "truncated": False,
    }
    if not artifact_id:
        document["reason"] = "no stored artifact reference"
        return document
    artifact = db.query(Artifact).filter(Artifact.id == artifact_id).first()
    if artifact is None:
        document["reason"] = "artifact row not found"
        return document
    document["checksum_expected"] = artifact.checksum_sha256
    document["size_bytes"] = artifact.size_bytes
    document["artifact_type"] = artifact.artifact_type
    document["redaction_state"] = artifact.redaction_state
    path = Path(artifact.path)
    if not path.exists():
        document["reason"] = "artifact file missing on disk"
        return document
    data = path.read_bytes()
    actual = compute_sha256(data)
    document["checksum_actual"] = actual
    document["verified"] = actual == artifact.checksum_sha256
    text = data.decode("utf-8", errors="replace")
    document["excerpt"] = text[:_EXCERPT_LIMIT]
    document["truncated"] = len(text) > _EXCERPT_LIMIT
    return document


def resolve_evidence(
    db: Session,
    artifacts_dir: Path | None,
    artifact_id: str | None,
    locator: Any = None,
) -> dict[str, Any]:
    """Evidence verification document for one stored artifact reference.

    Uses ``ArtifactRegistry.resolve_evidence`` when that peer-owned resolver is
    present and falls back to an equivalent local computation otherwise, so the
    report can always state the checksum and whether it verifies.
    """
    resolver: Any = None
    if artifacts_dir is not None:
        try:
            registry = ArtifactRegistry(artifacts_dir)
        except Exception:  # noqa: BLE001 - evidence rendering must never abort a report
            registry = None
        if registry is not None:
            resolver = getattr(registry, "resolve_evidence", None)
    if callable(resolver):
        resolved: Any = None
        try:
            resolved = resolver(db, artifact_id, locator)
        except Exception:  # noqa: BLE001 - fall back rather than lose the report
            resolved = None
        if isinstance(resolved, dict):
            document = {str(key): value for key, value in resolved.items()}
            document.setdefault("artifact_id", artifact_id)
            return document
    return _fallback_evidence(db, artifact_id)


def evidence_rows(db: Session, finding_id: str) -> list[FindingEvidence]:
    return (
        db.query(FindingEvidence)
        .filter(FindingEvidence.finding_id == finding_id)
        .order_by(FindingEvidence.is_primary.desc(), FindingEvidence.scanner_name.asc())
        .all()
    )


def evidence_document(
    db: Session,
    artifacts_dir: Path | None,
    row: FindingEvidence,
) -> dict[str, Any]:
    locator = _parse_locator(row.locator)
    verification = resolve_evidence(db, artifacts_dir, row.artifact_id, locator)
    return {
        "scanner": row.scanner_name,
        "scanner_version": row.scanner_version,
        "rule_id": row.rule_id,
        "tool_status": row.tool_status,
        "artifact_id": row.artifact_id,
        "artifact_checksum": row.artifact_checksum,
        "locator": locator,
        "excerpt": row.excerpt,
        "is_primary": row.is_primary,
        "verified": bool(verification.get("verified")),
        "verification": verification,
    }


def finding_document(
    db: Session,
    finding: FindingORM,
    artifacts_dir: Path | None,
    *,
    include_evidence: bool = True,
) -> dict[str, Any]:
    """Machine-readable finding document with its stored evidence list."""
    document: dict[str, Any] = {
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
    }
    if include_evidence:
        document["evidence"] = [
            evidence_document(db, artifacts_dir, row) for row in evidence_rows(db, finding.id)
        ]
    return document


def evidence_artifacts(
    db: Session,
    artifacts_dir: Path | None,
    run_id: str,
) -> list[dict[str, Any]]:
    """Every artifact stored for a run, with its verification result."""
    artifacts = db.query(Artifact).filter(Artifact.analysis_run_id == run_id).all()
    documents: list[dict[str, Any]] = []
    for artifact in sorted(artifacts, key=lambda item: (item.artifact_type, item.id)):
        verification = resolve_evidence(db, artifacts_dir, artifact.id)
        deadline = artifact.retention_deadline
        documents.append(
            {
                "id": artifact.id,
                "artifact_type": artifact.artifact_type,
                "checksum_sha256": artifact.checksum_sha256,
                "size_bytes": artifact.size_bytes,
                "redaction_state": artifact.redaction_state,
                "retention_deadline": deadline.isoformat() if isinstance(deadline, datetime) else None,
                "verified": bool(verification.get("verified")),
                "path": artifact.path,
            }
        )
    return documents


# ---------------------------------------------------------------------------
# report generation
# ---------------------------------------------------------------------------
class ExportService:
    def __init__(self, artifacts_dir: Path | None = None) -> None:
        self.query_service = QueryService()
        self.artifacts_dir = artifacts_dir

    def export_patch(self, db: Session, run_id: str, output_path: Path) -> Path:
        diff_text = self.query_service.get_diff(db, run_id)
        if not diff_text or not diff_text.strip():
            raise AutoFixError(f"No patch diff available for run {run_id}", ExitCode.INVALID_ARGUMENTS_OR_CONFIG)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(diff_text, encoding="utf-8")
        return output_path

    # -- SARIF ------------------------------------------------------------
    def generate_sarif(self, db: Session, run_id: str) -> dict[str, Any]:
        run = self.query_service.get_run(db, run_id)
        summary = parse_scanner_summary(run.scanner_summary)
        findings = _sorted_findings(self.query_service.list_findings(db, run_id))

        rules: dict[str, dict[str, Any]] = {}
        results: list[dict[str, Any]] = []
        for finding in findings:
            rules.setdefault(
                finding.rule_id,
                {
                    "id": finding.rule_id,
                    "name": finding.rule_id,
                    "shortDescription": {"text": finding.title},
                    "fullDescription": {"text": finding.description or finding.title},
                    "properties": {
                        "category": finding.category,
                        "ruleFamily": finding.rule_family,
                        "severity": finding.severity,
                        "sourceScanner": finding.source_scanner,
                    },
                },
            )
            rows = evidence_rows(db, finding.id)
            artifact_id = None
            checksum = None
            for row in rows:
                if artifact_id is None and row.artifact_id:
                    artifact_id = row.artifact_id
                    checksum = row.artifact_checksum
            results.append(
                {
                    "ruleId": finding.rule_id,
                    "level": SEVERITY_TO_SARIF_LEVEL.get(finding.severity.lower(), "warning"),
                    "message": {"text": finding.title},
                    "locations": [
                        {
                            "physicalLocation": {
                                "artifactLocation": {"uri": finding.file_path or "unknown"},
                                "region": {
                                    "startLine": finding.start_line or 1,
                                    "endLine": finding.end_line or (finding.start_line or 1),
                                },
                            }
                        }
                    ],
                    "partialFingerprints": {"autofixFingerprint": finding.fingerprint},
                    "properties": {
                        "fingerprint": finding.fingerprint,
                        "category": finding.category,
                        "sourceScanner": finding.source_scanner,
                        "sourcesCount": finding.sources_count,
                        "severity": finding.severity,
                        "confidence": finding.confidence,
                        "evidenceArtifactId": artifact_id,
                        "evidenceArtifactChecksum": checksum,
                    },
                }
            )

        gaps = gaps_from_summary(summary)
        notifications = [{"level": "error", "message": {"text": gap}} for gap in gaps]
        return {
            "$schema": SARIF_SCHEMA,
            "version": "2.1.0",
            "runs": [
                {
                    "tool": {
                        "driver": {
                            "name": "CodeMend",
                            "version": TOOL_VERSION,
                            "informationUri": TOOL_URI,
                            "rules": [rules[rule_id] for rule_id in sorted(rules)],
                        }
                    },
                    "invocations": [
                        {
                            "executionSuccessful": not gaps,
                            "toolExecutionNotifications": notifications,
                        }
                    ],
                    "results": results,
                    "properties": {
                        "runId": run.id,
                        "matrixId": run.matrix_id,
                        "policyDigest": run.policy_digest,
                        "status": run.status,
                    },
                }
            ],
        }

    # -- JSON -------------------------------------------------------------
    def generate_json_report(self, db: Session, run_id: str) -> dict[str, Any]:
        run = self.query_service.get_run(db, run_id)
        summary = parse_scanner_summary(run.scanner_summary)
        repo = db.query(Repository).filter(Repository.id == run.repository_id).first()
        findings = _sorted_findings(self.query_service.list_findings(db, run_id))
        scanners = _sorted_scanners(summary)

        finding_documents = [
            finding_document(db, finding, self.artifacts_dir) for finding in findings
        ]
        return {
            "run_id": run.id,
            "repository": repo.canonical_location if repo else "unknown",
            "repository_id": run.repository_id,
            "base_commit_sha": run.base_commit_sha,
            "status": run.status,
            "mode": run.run_type or "report",
            "matrix_id": run.matrix_id,
            "policy_digest": run.policy_digest,
            "started_at": run.started_at.isoformat() if run.started_at else None,
            "finished_at": run.finished_at.isoformat() if run.finished_at else None,
            "threshold": summary.get("threshold"),
            "clean": bool(summary.get("clean", False)),
            "summary": {
                "findings_total": summary.get("findings_count", len(findings)),
                "finding_groups": summary.get("finding_groups", len(findings)),
                "by_severity": severity_counts(summary),
                "scanners_configured": [doc.get("scanner_id") for doc in scanners],
                "scanners_run": _as_list(summary.get("scanners_run")),
                "scanners_failed": _as_list(summary.get("scanners_failed")),
                "scanners_not_run": _as_list(summary.get("scanners_not_run")),
            },
            "scanners": scanners,
            "gaps": gaps_from_summary(summary),
            "findings": finding_documents,
            "evidence_artifacts": evidence_artifacts(db, self.artifacts_dir, run_id),
        }

    # -- text -------------------------------------------------------------
    def generate_text_report(self, db: Session, run_id: str) -> str:
        run = self.query_service.get_run(db, run_id)
        summary = parse_scanner_summary(run.scanner_summary)
        repo = db.query(Repository).filter(Repository.id == run.repository_id).first()
        findings = _sorted_findings(self.query_service.list_findings(db, run_id))
        scanners = _sorted_scanners(summary)
        gaps = gaps_from_summary(summary)
        counts = severity_counts(summary)

        rule = "=" * 78
        lines: list[str] = [
            rule,
            "CodeMend Analysis Report",
            rule,
            f"Run ID:     {run.id}",
            f"Repository: {sanitize_terminal_string(repo.canonical_location) if repo else 'unknown'}",
            f"Base SHA:   {run.base_commit_sha}",
            f"Matrix:     {run.matrix_id or 'unknown'}",
            f"Policy SHA: {run.policy_digest or 'unknown'}",
            f"Status:     {run.status}",
            f"Mode:       {run.run_type or 'report'}",
            f"Started:    {run.started_at.isoformat() if run.started_at else 'unknown'}",
            f"Finished:   {run.finished_at.isoformat() if run.finished_at else 'unknown'}",
            "",
            "Scanner executions",
            "-" * 78,
        ]

        header = (
            f"{'scanner':<18}{'version':<14}{'status':<14}{'exit':<6}"
            f"{'duration':<10}{'findings':<10}artifact-checksum"
        )
        lines.append(header)
        if not scanners:
            lines.append("(no scanner executions were recorded for this run)")
        for scanner in scanners:
            version = str(scanner.get("scanner_version") or "-")
            status = str(scanner.get("status") or "unknown")
            exit_code = scanner.get("exit_code")
            duration = scanner.get("duration_seconds")
            duration_text = f"{float(duration):.2f}s" if isinstance(duration, (int, float)) else "-"
            checksum = str(scanner.get("raw_output_checksum") or "-")
            lines.append(
                f"{str(scanner.get('scanner_id') or 'unknown'):<18}"
                f"{version[:13]:<14}"
                f"{status:<14}"
                f"{str(exit_code) if exit_code is not None else '-':<6}"
                f"{duration_text:<10}"
                f"{str(scanner.get('findings_count', 0)):<10}"
                f"{checksum}"
            )
            if status != "completed":
                reason = scanner.get("reason") or status
                lines.append(f"    ! {status}: {sanitize_terminal_string(str(reason))}")

        lines.extend(["", "GAPS (scanners that did not run)", "-" * 78])
        if gaps:
            lines.extend(f"- {sanitize_terminal_string(gap)}" for gap in gaps)
        else:
            lines.append("- none: every configured scanner completed")

        lines.extend(["", "Severity summary", "-" * 78])
        lines.append(
            "critical={critical}  high={high}  medium={medium}  low={low}  info={info}".format(
                critical=counts.get("critical", 0),
                high=counts.get("high", 0),
                medium=counts.get("medium", 0),
                low=counts.get("low", 0),
                info=counts.get("info", 0),
            )
        )
        lines.append(
            f"findings_total={summary.get('findings_count', len(findings))}  "
            f"finding_groups={summary.get('finding_groups', len(findings))}  "
            f"threshold={summary.get('threshold')}"
        )

        lines.extend(["", f"Findings ({len(findings)})", "-" * 78])
        if not findings:
            lines.append("(no findings were recorded)")
        for index, finding in enumerate(findings, 1):
            lines.append(
                f"{index}. [{finding.severity.upper()}] {sanitize_terminal_string(finding.title)}"
            )
            lines.append(
                f"   Location: {finding.file_path or 'unknown'}:{finding.start_line or '?'}"
                f"-{finding.end_line or (finding.start_line or '?')}"
            )
            lines.append(
                f"   Rule:     {finding.rule_id} (source scanner: {finding.source_scanner}); "
                f"sources_count={finding.sources_count}"
            )
            if finding.remediation:
                lines.append(f"   Fix:      {sanitize_terminal_string(finding.remediation)}")
            for row in evidence_rows(db, finding.id):
                locator = _parse_locator(row.locator)
                verification = resolve_evidence(db, self.artifacts_dir, row.artifact_id, locator)
                verified = "yes" if verification.get("verified") else "no"
                lines.append(
                    f"   Evidence: scanner={row.scanner_name} rule={row.rule_id} "
                    f"artifact={row.artifact_id or 'none'} checksum={row.artifact_checksum or 'none'} "
                    f"verified={verified}"
                )
                if row.excerpt:
                    lines.append(f"             excerpt: {sanitize_terminal_string(row.excerpt)}")
            lines.append("")

        lines.extend(
            [
                rule,
                "NOTICE: a passing scan is not a guarantee. Scanners cover a bounded set of",
                "rules and only report what they were able to detect; the repository was not",
                "proven free of defects or vulnerabilities.",
            ]
        )
        return "\n".join(lines)

    # -- markdown ---------------------------------------------------------
    def generate_markdown_report(self, db: Session, run_id: str) -> str:
        """Markdown report following the reporting contract (spec section 15).

        The proposal names Markdown as one of three report formats. The
        sections below follow its contract: identity, result, scanner
        coverage, findings, repairs, verification, approvals, and the explicit
        limitations of what was and was not checked.
        """
        run = self.query_service.get_run(db, run_id)
        summary = parse_scanner_summary(run.scanner_summary)
        repo = db.query(Repository).filter(Repository.id == run.repository_id).first()
        findings = _sorted_findings(self.query_service.list_findings(db, run_id))
        scanners = _sorted_scanners(summary)
        gaps = gaps_from_summary(summary)
        counts = severity_counts(summary)

        attempts = (
            db.query(RepairAttempt)
            .filter(RepairAttempt.analysis_run_id == run_id)
            .order_by(RepairAttempt.started_at.asc())
            .all()
        )
        approvals = (
            db.query(AuditEvent)
            .filter(
                AuditEvent.analysis_run_id == run_id,
                AuditEvent.event_type.in_(("patch_applied_to_branch", "candidate_rejected")),
            )
            .order_by(AuditEvent.timestamp.asc())
            .all()
        )

        lines: list[str] = []
        lines.append("# CodeMend run report")
        lines.append("")
        lines.append(f"- **Run ID**: {run.id}")
        lines.append(f"- **Tool version**: {TOOL_VERSION}")
        location = repo.canonical_location if repo else "unknown"
        lines.append(f"- **Repository**: {sanitize_terminal_string(location)}")
        lines.append(f"- **Base commit**: `{run.base_commit_sha}`")
        lines.append(f"- **Mode**: {run.run_type or 'audit'}")
        lines.append(f"- **Scanner matrix**: {run.matrix_id or 'unknown'}")
        lines.append(f"- **Policy digest**: {run.policy_digest or 'unknown'}")
        lines.append(f"- **Status**: {run.status}")
        started = run.started_at.isoformat() if run.started_at else "unknown"
        finished = run.finished_at.isoformat() if run.finished_at else "not finished"
        lines.append(f"- **Started**: {started}")
        lines.append(f"- **Finished**: {finished}")
        lines.append("")

        lines.append("## Result")
        lines.append("")
        outcome = "no findings were recorded" if not findings else "findings present"
        lines.append(
            f"{outcome} -- critical={counts.get('critical', 0)}, high={counts.get('high', 0)}, "
            f"medium={counts.get('medium', 0)}, low={counts.get('low', 0)}, info={counts.get('info', 0)}."
        )
        lines.append("")

        lines.append("## Scanner coverage")
        lines.append("")
        lines.append("| Scanner | Version | Status | Exit | Duration | Findings |")
        lines.append("|---|---|---|---:|---:|---:|")
        if not scanners:
            lines.append("| _(no scanner executions were recorded)_ | | | | | |")
        for scanner in scanners:
            duration = scanner.get("duration_seconds")
            duration_text = f"{float(duration):.2f}s" if isinstance(duration, (int, float)) else "-"
            lines.append(
                f"| {scanner.get('scanner_id') or 'unknown'} "
                f"| {scanner.get('scanner_version') or '-'} "
                f"| {scanner.get('status') or 'unknown'} "
                f"| {scanner.get('exit_code') if scanner.get('exit_code') is not None else '-'} "
                f"| {duration_text} "
                f"| {scanner.get('findings_count', 0)} |"
            )
        lines.append("")

        lines.append("## Coverage gaps")
        lines.append("")
        if gaps:
            lines.extend(f"- {sanitize_terminal_string(str(gap))}" for gap in gaps)
        else:
            lines.append("- none: every configured scanner completed")
        lines.append("")

        lines.append("## Findings")
        lines.append("")
        if not findings:
            lines.append("No findings were recorded for this run.")
        for finding in findings:
            location_text = f"{finding.file_path or 'unknown'}:{finding.start_line or '?'}"
            lines.append(f"### [{finding.severity.upper()}] {sanitize_terminal_string(finding.title)}")
            lines.append("")
            lines.append(f"- **Location**: {location_text}")
            lines.append(f"- **Rule**: `{finding.rule_id}` (source scanner: `{finding.source_scanner}`)")
            lines.append(f"- **Category**: {finding.category}")
            lines.append(f"- **Confidence**: {finding.confidence}")
            lines.append(f"- **Status**: {finding.status}")
            if finding.remediation:
                lines.append(f"- **Remediation**: {sanitize_terminal_string(finding.remediation)}")
            lines.append(f"- **Evidence**: {finding.sources_count} observation(s) stored")
            lines.append("")

        lines.append("## Repairs and verification")
        lines.append("")
        if not attempts:
            lines.append("No repair was attempted for this run.")
        for attempt in attempts:
            lines.append(
                f"- **{attempt.status}** -- attempt `{attempt.id[:8]}`, "
                f"base `{attempt.base_commit_sha[:12]}`"
            )
            checks = (
                db.query(VerificationCheck)
                .filter(VerificationCheck.repair_attempt_id == attempt.id)
                .all()
            )
            for check in checks:
                lines.append(f"  - {check.check_type}: {check.status}")
        lines.append("")

        lines.append("## Approval decisions")
        lines.append("")
        if not approvals:
            lines.append("No approval or rejection was recorded for this run.")
        for event in approvals:
            lines.append(f"- `{event.event_type}` at {event.timestamp.isoformat()}")
        lines.append("")

        lines.append("## Limitations")
        lines.append("")
        lines.append(
            "- A passing scan is not a guarantee. Scanners cover a bounded set of rules and "
            "report only what they were able to detect."
        )
        if gaps:
            lines.append(
                f"- {len(gaps)} check(s) did not run; the coverage gaps above are not clean results."
            )
        lines.append(
            "- No claim of a verified repair is made unless every required verification check "
            "recorded a real pass."
        )
        lines.append("")
        return "\n".join(lines)

    def generate_report(
        self,
        db: Session,
        run_id: str,
        fmt: str = "text",
        output_path: Path | None = None,
    ) -> str:
        normalized = (fmt or "text").strip().lower()
        if normalized == "sarif":
            out_str = json.dumps(self.generate_sarif(db, run_id), indent=2, sort_keys=False)
        elif normalized == "json":
            out_str = json.dumps(self.generate_json_report(db, run_id), indent=2, sort_keys=True)
        elif normalized in ("markdown", "md"):
            out_str = self.generate_markdown_report(db, run_id)
        elif normalized in ("text", "txt"):
            out_str = self.generate_text_report(db, run_id)
        else:
            raise AutoFixError(
                f"Unknown report format: {fmt!r}. Expected one of: text, markdown, json, sarif.",
                ExitCode.INVALID_ARGUMENTS_OR_CONFIG,
            )

        if output_path:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(out_str, encoding="utf-8")

        return out_str
