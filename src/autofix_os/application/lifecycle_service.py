"""Lifecycle application service: resume, cancel, and clean."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.orm import Session

from autofix_os.application.query_service import QueryService
from autofix_os.artifacts.registry import confined_artifact_path
from autofix_os.audit.audit import record_event
from autofix_os.db.models import Artifact, RepairAttempt, RepairTask
from autofix_os.orchestration.state_machine import can_transition, transition


@dataclass
class CleanSummary:
    dry_run: bool
    worktrees_removed: list[str]
    artifacts_removed: list[str]
    bytes_freed: int


class LifecycleService:
    def __init__(self, worktrees_dir: Path, artifacts_dir: Path) -> None:
        self.worktrees_dir = worktrees_dir
        self.artifacts_dir = artifacts_dir
        self.query_service = QueryService()

    def cancel_run(self, db: Session, run_id: str) -> None:
        run = self.query_service.get_run(db, run_id)
        if run.status in ("completed", "cancelled", "failed"):
            return  # Already settled

        run.status = "cancelled"
        run.finished_at = datetime.now(UTC)

        # Cancel active repair tasks
        tasks = db.query(RepairTask).filter(RepairTask.analysis_run_id == run_id).all()
        for t in tasks:
            if can_transition(t.status, "cancelled"):
                t.status = transition(t.status, "cancelled")
                t.outcome_reason = "Cancelled by user request"

        attempts = db.query(RepairAttempt).filter(RepairAttempt.analysis_run_id == run_id).all()
        for a in attempts:
            if a.status not in ("verified", "rejected", "failed"):
                a.status = "cancelled"

        db.commit()

        record_event(
            db,
            repository_id=run.repository_id,
            analysis_run_id=run.id,
            event_type="run_cancelled",
            actor="autofix_cli",
        )

    def resume_run(self, db: Session, run_id: str) -> str:
        run = self.query_service.get_run(db, run_id)
        if run.status == "completed":
            return f"Run {run_id} is already completed."

        # Mark run resumable / in progress
        run.status = "running"
        db.commit()

        record_event(
            db,
            repository_id=run.repository_id,
            analysis_run_id=run.id,
            event_type="run_resumed",
            actor="autofix_cli",
        )
        return f"Run {run_id} resumed from last persistent checkpoint."

    def clean_resources(self, db: Session, dry_run: bool = True) -> CleanSummary:
        worktrees_removed: list[str] = []
        artifacts_removed: list[str] = []
        bytes_freed = 0

        # Scan worktrees directory for AutoFix-owned directories
        if self.worktrees_dir.exists():
            for p in self.worktrees_dir.iterdir():
                if p.is_dir() and (p.name.startswith("repair-") or "autofix" in p.name.lower()):
                    size = sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
                    worktrees_removed.append(str(p))
                    bytes_freed += size
                    if not dry_run:
                        shutil.rmtree(p, ignore_errors=True)

        # Scan expired artifacts past retention deadline
        now = datetime.now(UTC)
        expired = db.query(Artifact).filter(Artifact.retention_deadline < now).all()
        for art in expired:
            art_path = confined_artifact_path(self.artifacts_dir, art)
            if art_path is not None and art_path.exists():
                bytes_freed += art.size_bytes
                artifacts_removed.append(str(art_path))
                if not dry_run:
                    art_path.unlink(missing_ok=True)
            if not dry_run:
                db.delete(art)

        if not dry_run:
            db.commit()

        return CleanSummary(
            dry_run=dry_run,
            worktrees_removed=worktrees_removed,
            artifacts_removed=artifacts_removed,
            bytes_freed=bytes_freed,
        )
