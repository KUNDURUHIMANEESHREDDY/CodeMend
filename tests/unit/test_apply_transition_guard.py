"""The accept path must cross the guarded transition (audit finding R1).

``apply_verified_patch`` used to trust the run: it re-checked the base commit and
the approved patch digest, but it never re-checked the policy the patch was
approved under and it never asked *who* was accepting. A policy revoked between
the repair and the acceptance, or a second operator accepting a patch somebody
else approved, still produced a branch.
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
from autofix_os.domain.errors import AutoFixError
from autofix_os.domain.exit_codes import ExitCode
from autofix_os.orchestration.run_state_machine import RUN_TRANSITION_REFUSED
from autofix_os.persistence.database import get_session
from autofix_os.policy.policy import policy_digest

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


def _seed(tmp_path: Path, *, approved_digest: str | None) -> tuple[Path, Path, str, str]:
    """A git repo, a run, and the rows a verified repair leaves behind."""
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
        run = AnalysisRun(
            repository_id=repository.id,
            base_commit_sha=base,
            status="completed",
            policy_digest=approved_digest,
        )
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
            status="discovered",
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
        db.add(
            PatchArtifact(
                repair_attempt_id=attempt.id,
                content_hash=hashlib.sha256(PATCH.encode()).hexdigest(),
                diff_ref=None,
                base_commit_sha=base,
                status="candidate",
            )
        )
        db.flush()
        patch_file = tmp_path / "artifacts" / "verified_patch.txt"
        patch_file.parent.mkdir(parents=True, exist_ok=True)
        patch_file.write_bytes(PATCH.encode("utf-8"))
        db.add(
            Artifact(
                analysis_run_id=run.id,
                repair_attempt_id=attempt.id,
                artifact_type="verified_patch",
                path=str(patch_file),
                checksum_sha256=hashlib.sha256(PATCH.encode()).hexdigest(),
                size_bytes=len(PATCH.encode("utf-8")),
            )
        )
        db.flush()
        patch_artifact = (
            db.query(PatchArtifact).filter(PatchArtifact.repair_attempt_id == attempt.id).one()
        )
        patch_artifact.status = "verified"
        patch_artifact.diff_ref = (
            db.query(Artifact).filter(Artifact.repair_attempt_id == attempt.id).one()
        ).id
        finding.status = "repaired"
        run_id = run.id
    return repo, db_path, run_id, base


def test_acceptance_with_unchanged_policy_applies(tmp_path: Path) -> None:
    """The happy path still works once the guard is in the way."""
    config = AutoFixConfig()
    repo, db_path, run_id, _base = _seed(tmp_path, approved_digest=policy_digest(config))

    with get_session(db_path) as db:
        sha = ApplyService(config, mode="assist").apply_verified_patch(
            db, run_id, new_branch="autofix/guarded-ok"
        )

    assert _git(repo, "rev-parse", "autofix/guarded-ok") == sha


def test_policy_revoked_before_acceptance_is_refused(tmp_path: Path) -> None:
    """The digest the patch was approved under is not the policy in force."""
    config = AutoFixConfig()
    repo, db_path, run_id, _base = _seed(tmp_path, approved_digest="0" * 64)

    with get_session(db_path) as db, pytest.raises(AutoFixError) as excinfo:
        ApplyService(config, mode="assist").apply_verified_patch(
            db, run_id, new_branch="autofix/revoked"
        )

    assert excinfo.value.exit_code == ExitCode.APPROVAL_REQUIRED
    assert "policy digest changed" in str(excinfo.value)
    assert not _branch_exists(repo, "autofix/revoked")


def test_refusal_is_written_to_the_audit_chain(tmp_path: Path) -> None:
    """A refusal is an auditable event, not only a log line."""
    config = AutoFixConfig()
    _repo, db_path, run_id, _base = _seed(tmp_path, approved_digest="0" * 64)

    with get_session(db_path) as db, pytest.raises(AutoFixError):
        ApplyService(config, mode="assist").apply_verified_patch(
            db, run_id, new_branch="autofix/revoked"
        )

    with get_session(db_path) as db:
        events = (
            db.query(AuditEvent)
            .filter(AuditEvent.event_type == RUN_TRANSITION_REFUSED)
            .all()
        )
        assert events
        assert json.loads(events[0].details or "{}").get("reason") == "policy_changed"


def test_a_different_operator_cannot_accept_somebody_elses_approval(tmp_path: Path) -> None:
    """The approval names an operator; a second one may not reuse it."""
    config = AutoFixConfig()
    repo, db_path, run_id, _base = _seed(tmp_path, approved_digest=policy_digest(config))

    with get_session(db_path) as db:
        ApplyService(config, mode="assist").apply_verified_patch(
            db, run_id, new_branch="autofix/alice", approver="alice"
        )

    with get_session(db_path) as db, pytest.raises(AutoFixError) as excinfo:
        ApplyService(config, mode="assist").apply_verified_patch(
            db, run_id, new_branch="autofix/bob", approver="bob"
        )

    assert excinfo.value.exit_code == ExitCode.APPROVAL_REQUIRED
    assert "approved by 'alice'" in str(excinfo.value)
    assert not _branch_exists(repo, "autofix/bob")


def test_moved_base_commit_is_refused(tmp_path: Path) -> None:
    """A patch planned against another base is not applied to this one."""
    config = AutoFixConfig()
    repo, db_path, run_id, _base = _seed(tmp_path, approved_digest=policy_digest(config))
    (repo / "other.txt").write_text("moved\n", encoding="utf-8", newline="\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "move")

    with get_session(db_path) as db, pytest.raises(AutoFixError) as excinfo:
        ApplyService(config, mode="assist").apply_verified_patch(
            db, run_id, new_branch="autofix/moved"
        )

    assert excinfo.value.exit_code == ExitCode.REPAIR_UNVERIFIED_OR_REJECTED
    assert not _branch_exists(repo, "autofix/moved")


def test_without_a_config_the_acceptance_is_refused(tmp_path: Path) -> None:
    """No policy in hand, no acceptance: the protected path fails closed."""
    repo, db_path, run_id, _base = _seed(tmp_path, approved_digest="0" * 64)

    with get_session(db_path) as db, pytest.raises(MissingPolicyConfigurationError):
        ApplyService().apply_verified_patch(db, run_id, new_branch="autofix/legacy")

    assert not _branch_exists(repo, "autofix/legacy")
