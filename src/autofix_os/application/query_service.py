"""Query application service: inspect runs, findings, diffs, and logs."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from autofix_os.db.models import (
    AnalysisRun,
    Artifact,
    PatchArtifact,
    RepairAttempt,
    Repository,
)
from autofix_os.db.models import (
    Finding as FindingORM,
)
from autofix_os.domain.errors import AutoFixError
from autofix_os.domain.exit_codes import ExitCode
from autofix_os.scanners.adapter import severity_rank
from autofix_os.scanners.registry import canonical_scanner_id


def parse_scanner_summary(raw: str | None) -> dict[str, Any]:
    """Parse the persisted ``AnalysisRun.scanner_summary`` JSON document.

    Returns an empty document rather than raising, so a legacy or corrupt row
    degrades to "nothing recorded" instead of breaking a report.
    """
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


@dataclass
class RunSummary:
    id: str
    repository_path: str
    base_commit_sha: str
    status: str
    mode: str
    started_at: str
    finished_at: str | None
    findings_count: int
    scanner_summary: dict[str, Any] | None


class QueryService:
    def get_run(self, db: Session, run_id: str) -> AnalysisRun:
        run = db.query(AnalysisRun).filter(AnalysisRun.id == run_id).first()
        if not run:
            raise AutoFixError(f"Run ID not found: {run_id}", ExitCode.INVALID_ARGUMENTS_OR_CONFIG)
        return run

    def resolve_run_id(self, db: Session, run_ref: str) -> str:
        """Resolve a run reference, including the ``latest`` alias.

        The proposal's user journeys use ``repofix report latest`` and
        ``repofix diff latest``, so ``latest`` resolves to the most recently
        started run.
        """
        reference = (run_ref or "").strip()
        if reference.lower() != "latest":
            return reference
        run = db.query(AnalysisRun).order_by(AnalysisRun.started_at.desc()).first()
        if run is None:
            raise AutoFixError(
                "No runs have been recorded yet, so 'latest' cannot be resolved.",
                ExitCode.INVALID_ARGUMENTS_OR_CONFIG,
            )
        return run.id

    def list_runs(self, db: Session, limit: int = 20) -> list[RunSummary]:
        runs = db.query(AnalysisRun).order_by(AnalysisRun.started_at.desc()).limit(limit).all()
        summaries: list[RunSummary] = []
        for r in runs:
            repo = db.query(Repository).filter(Repository.id == r.repository_id).first()
            f_count = db.query(FindingORM).filter(FindingORM.analysis_run_id == r.id).count()
            scan_sum = parse_scanner_summary(r.scanner_summary)
            summaries.append(
                RunSummary(
                    id=r.id,
                    repository_path=repo.canonical_location if repo else "unknown",
                    base_commit_sha=r.base_commit_sha[:12],
                    status=r.status,
                    mode=r.run_type or "report",
                    started_at=r.started_at.isoformat() if r.started_at else "",
                    finished_at=r.finished_at.isoformat() if r.finished_at else None,
                    findings_count=f_count,
                    scanner_summary=scan_sum,
                )
            )
        return summaries

    def list_findings(
        self,
        db: Session,
        run_id: str,
        severity: str | None = None,
        status: str | None = None,
        category: str | None = None,
        scanner: str | None = None,
        sort: str | None = None,
        limit: int | None = None,
    ) -> list[FindingORM]:
        """Findings for one run, filterable and deterministically sortable.

        ``sort`` accepts ``severity`` / ``file`` / ``rule``; when it is omitted the
        stored order is preserved. ``limit`` is applied *after* sorting, so the
        operator always sees the top of the chosen ordering.
        """
        self.get_run(db, run_id)
        query = db.query(FindingORM).filter(FindingORM.analysis_run_id == run_id)
        if severity:
            query = query.filter(FindingORM.severity == severity.lower())
        if status:
            query = query.filter(FindingORM.status == status.lower())
        if category:
            query = query.filter(func.lower(FindingORM.category) == category.lower())
        if scanner:
            query = query.filter(func.lower(FindingORM.source_scanner) == canonical_scanner_id(scanner))

        findings = list(query.all())
        if sort == "severity":
            findings.sort(
                key=lambda f: (
                    -severity_rank(f.severity),
                    f.file_path or "",
                    f.start_line or 0,
                    f.rule_id,
                )
            )
        elif sort == "file":
            findings.sort(key=lambda f: (f.file_path or "", f.start_line or 0, f.rule_id))
        elif sort == "rule":
            findings.sort(key=lambda f: (f.rule_id, f.file_path or "", f.start_line or 0))
        if limit is not None and limit >= 0:
            findings = findings[:limit]
        return findings

    def scanner_summary(self, db: Session, run_id: str) -> dict[str, Any]:
        """Persisted scanner summary document for *run_id* (``{}`` when absent)."""
        run = self.get_run(db, run_id)
        return parse_scanner_summary(run.scanner_summary)

    def get_diff(self, db: Session, run_id: str, finding_id: str | None = None) -> str:
        self.get_run(db, run_id)
        query = db.query(RepairAttempt).filter(RepairAttempt.analysis_run_id == run_id)
        if finding_id:
            query = query.filter(RepairAttempt.finding_id == finding_id)
        attempt = query.order_by(RepairAttempt.started_at.desc()).first()
        if not attempt:
            return ""

        # Retrieve patch artifact
        patch_art = db.query(PatchArtifact).filter(PatchArtifact.repair_attempt_id == attempt.id).first()
        if patch_art and patch_art.diff_ref:
            artifact = db.query(Artifact).filter(Artifact.id == patch_art.diff_ref).first()
            if artifact:
                from pathlib import Path
                art_file = Path(artifact.path)
                if art_file.exists():
                    return art_file.read_text(encoding="utf-8")
        from autofix_os.db.models import Patch
        patch = db.query(Patch).filter(Patch.repair_attempt_id == attempt.id).first()
        return patch.diff or "" if patch else ""

    def get_logs(self, db: Session, run_id: str) -> list[str]:
        self.get_run(db, run_id)
        from autofix_os.db.models import AuditEvent
        events = db.query(AuditEvent).filter(AuditEvent.analysis_run_id == run_id).order_by(AuditEvent.timestamp.asc()).all()
        lines: list[str] = []
        for ev in events:
            detail_str = f" - {ev.details}" if ev.details else ""
            lines.append(f"[{ev.timestamp.isoformat()}] [{ev.event_type}] actor={ev.actor}{detail_str}")
        return lines
