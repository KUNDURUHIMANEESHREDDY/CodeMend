"""The acceptance path fails closed when no configuration is supplied.

``ApplyService`` used to read a missing configuration as "no policy in hand"
and skip the guarded transition entirely: the acceptance then crossed
``APPROVAL_REQUIRED -> APPLY_CANDIDATE`` on adjacency alone, with no policy
digest, no approver check and no re-verified base commit. The acceptance is a
protected action, so a service built without a configuration must refuse it
rather than accept the patch unguarded.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import pytest

from autofix_os.application.apply_service import (
    ApplyService,
    MissingPolicyConfigurationError,
)
from autofix_os.config.schema import AutoFixConfig
from autofix_os.db.models import (
    AnalysisRun,
    Artifact,
    AuditEvent,
    Patch,
    PatchArtifact,
    RepairAttempt,
    Repository,
)
from autofix_os.db.models import Finding as FindingORM
from autofix_os.domain.exit_codes import ExitCode
from autofix_os.orchestration.run_state_machine import RUN_TRANSITION_REFUSED
from autofix_os.persistence.database import get_session

PATCH = """diff --git a/app.py b/app.py
--- a/app.py
+++ b/app.py
@@ -1,2 +1,2 @@
 def add(a, b):
-    return a - b
+    return a + b
"""


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)
    return proc.stdout.strip()


def _branch_exists(repo: Path, branch: str) -> bool:
    proc = subprocess.run(
        ["git", "rev-parse", "--verify", f"refs/heads/{branch}"],
        cwd=repo,
        capture_output=True,
    )
    return proc.returncode == 0


def _seed(tmp_path: Path) -> tuple[Path, Path, str]:
    """A git repo plus the rows a *verified* repair leaves behind."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "t")
    (repo / "app.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8", newline="\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "seed")
    base = _git(repo, "rev-parse", "HEAD")

    db_path = tmp_path / "state.db"
    with get_session(db_path) as db:
        repository = Repository(
            provider="local", display_name="repo", canonical_location=str(repo)
        )
        db.add(repository)
        db.flush()
        run = AnalysisRun(repository_id=repository.id, base_commit_sha=base, status="completed")
        db.add(run)
        db.flush()
        finding = FindingORM(
            repository_id=repository.id,
            analysis_run_id=run.id,
            fingerprint="fp-1",
            category="correctness",
            rule_id="RULE-1",
            title="subtracts instead of adding",
            severity="high",
            confidence="high",
            source_scanner="fake",
            status="repaired",
        )
        db.add(finding)
        db.flush()
        attempt = RepairAttempt(
            finding_id=finding.id,
            analysis_run_id=run.id,
            base_commit_sha=base,
            status="verified",
        )
        db.add(attempt)
        db.flush()
        db.add(Patch(repair_attempt_id=attempt.id, diff=PATCH, validation_status="applied"))
        patch_file = tmp_path / "artifacts" / "verified_patch.txt"
        patch_file.parent.mkdir(parents=True, exist_ok=True)
        patch_file.write_bytes(PATCH.encode("utf-8"))
        artifact = Artifact(
            analysis_run_id=run.id,
            repair_attempt_id=attempt.id,
            artifact_type="verified_patch",
            path=str(patch_file),
            checksum_sha256=hashlib.sha256(PATCH.encode()).hexdigest(),
            size_bytes=len(PATCH.encode("utf-8")),
        )
        db.add(artifact)
        db.flush()
        db.add(
            PatchArtifact(
                repair_attempt_id=attempt.id,
                content_hash=hashlib.sha256(PATCH.encode()).hexdigest(),
                diff_ref=artifact.id,
                base_commit_sha=base,
                status="verified",
            )
        )
        run_id = run.id
    return repo, db_path, run_id


def test_acceptance_without_a_configuration_is_refused(tmp_path: Path) -> None:
    """No policy in hand, no acceptance: the protected path fails closed."""
    repo, db_path, run_id = _seed(tmp_path)

    with get_session(db_path) as db, pytest.raises(MissingPolicyConfigurationError) as excinfo:
        ApplyService().apply_verified_patch(db, run_id, new_branch="autofix/unconfigured")

    assert excinfo.value.exit_code == ExitCode.APPROVAL_REQUIRED
    assert "no configuration was supplied" in str(excinfo.value)
    assert not _branch_exists(repo, "autofix/unconfigured")


def test_the_refusal_is_written_to_the_audit_chain(tmp_path: Path) -> None:
    """The refusal is an auditable event, not only an exception."""
    _repo, db_path, run_id = _seed(tmp_path)

    with get_session(db_path) as db, pytest.raises(MissingPolicyConfigurationError):
        ApplyService().apply_verified_patch(db, run_id, new_branch="autofix/unconfigured")

    with get_session(db_path) as db:
        events = (
            db.query(AuditEvent)
            .filter(AuditEvent.event_type == RUN_TRANSITION_REFUSED)
            .all()
        )
        assert events
        assert json.loads(events[0].details or "{}").get("reason") == "missing_evidence"


def test_the_same_acceptance_succeeds_with_a_configuration(tmp_path: Path) -> None:
    """The refusal is about the missing configuration, not about the patch."""
    repo, db_path, run_id = _seed(tmp_path)

    with get_session(db_path) as db:
        sha = ApplyService(AutoFixConfig()).apply_verified_patch(
            db, run_id, new_branch="autofix/configured"
        )

    assert _git(repo, "rev-parse", "autofix/configured") == sha
