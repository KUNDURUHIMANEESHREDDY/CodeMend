"""ApplyService regression tests: only positive verification evidence may reach a branch.

``apply_verified_patch`` used to need nothing but "a diff exists", so a run whose
attempt the verifier had persisted as ``rejected`` still produced a branch whose
commit message said "verified repair patch". The gate must read the rows the
verification engine writes, never a caller flag.
"""

from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

import pytest

from autofix_os.application.apply_service import ApplyService
from autofix_os.config.schema import AutoFixConfig
from autofix_os.db.models import (
    AnalysisRun,
    Artifact,
    Patch,
    PatchArtifact,
    RepairAttempt,
    Repository,
)
from autofix_os.db.models import (
    Finding as FindingORM,
)
from autofix_os.domain.errors import AutoFixError
from autofix_os.domain.exit_codes import ExitCode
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
    """A git repo plus the rows a *rejected* verification leaves behind."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "t")
    (repo / "app.py").write_text(
        "def add(a, b):\n    return a - b\n", encoding="utf-8", newline="\n"
    )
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
            status="discovered",
        )
        db.add(finding)
        db.flush()
        attempt = RepairAttempt(
            finding_id=finding.id,
            analysis_run_id=run.id,
            base_commit_sha=base,
            status="rejected",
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
        run_id = run.id
    return repo, db_path, run_id


def _record_verified_evidence(tmp_path: Path, db_path: Path, run_id: str, *, status: str) -> None:
    """Persist what the verification engine writes for an outcome of ``status``."""
    patch_file = tmp_path / "artifacts" / "verified_patch.txt"
    patch_file.parent.mkdir(parents=True, exist_ok=True)
    patch_file.write_bytes(PATCH.encode("utf-8"))
    with get_session(db_path) as db:
        attempt = db.query(RepairAttempt).filter(RepairAttempt.analysis_run_id == run_id).one()
        finding = db.query(FindingORM).filter(FindingORM.id == attempt.finding_id).one()
        artifact = Artifact(
            analysis_run_id=run_id,
            repair_attempt_id=attempt.id,
            artifact_type="verified_patch",
            path=str(patch_file),
            checksum_sha256=hashlib.sha256(PATCH.encode()).hexdigest(),
            size_bytes=len(PATCH.encode("utf-8")),
        )
        db.add(artifact)
        db.flush()
        patch_artifact = (
            db.query(PatchArtifact).filter(PatchArtifact.repair_attempt_id == attempt.id).one()
        )
        patch_artifact.status = status
        patch_artifact.diff_ref = artifact.id
        attempt.status = status
        finding.status = "repaired" if status == "verified" else "discovered"


def test_rejected_attempt_cannot_be_applied(tmp_path: Path) -> None:
    repo, db_path, run_id = _seed(tmp_path)
    with get_session(db_path) as db, pytest.raises(AutoFixError) as excinfo:
        ApplyService(AutoFixConfig()).apply_verified_patch(
            db, run_id, new_branch="autofix/from-rejected"
        )

    assert excinfo.value.exit_code == ExitCode.REPAIR_UNVERIFIED_OR_REJECTED
    assert "not 'verified'" in str(excinfo.value)
    assert not _branch_exists(repo, "autofix/from-rejected")


def test_verified_attempt_without_verified_artifact_cannot_be_applied(tmp_path: Path) -> None:
    """A status flip alone is not persisted verification evidence."""
    repo, db_path, run_id = _seed(tmp_path)
    with get_session(db_path) as db:
        attempt = db.query(RepairAttempt).filter(RepairAttempt.analysis_run_id == run_id).one()
        attempt.status = "verified"

    with get_session(db_path) as db, pytest.raises(AutoFixError) as excinfo:
        ApplyService(AutoFixConfig()).apply_verified_patch(
            db, run_id, new_branch="autofix/no-evidence"
        )

    assert excinfo.value.exit_code == ExitCode.REPAIR_UNVERIFIED_OR_REJECTED
    assert "patch artifact" in str(excinfo.value)
    assert not _branch_exists(repo, "autofix/no-evidence")


def test_verified_patch_is_applied_to_new_branch(tmp_path: Path) -> None:
    repo, db_path, run_id = _seed(tmp_path)
    _record_verified_evidence(tmp_path, db_path, run_id, status="verified")

    with get_session(db_path) as db:
        sha = ApplyService(AutoFixConfig()).apply_verified_patch(
            db, run_id, new_branch="autofix/verified"
        )

    assert _git(repo, "rev-parse", "autofix/verified") == sha
    blob = subprocess.run(["git", "show", f"{sha}:app.py"], cwd=repo, capture_output=True).stdout
    assert blob == b"def add(a, b):\n    return a + b\n"
