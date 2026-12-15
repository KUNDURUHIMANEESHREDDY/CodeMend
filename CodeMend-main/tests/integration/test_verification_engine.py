"""Independent verification engine tests.

These tests do not trust the repair path: they construct persisted attempts by
hand and prove that ``VerificationEngine`` re-materializes the base commit,
applies the stored patch in a fresh worktree, and only then decides the outcome.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from autofix_os.application.scan_service import ScanService
from autofix_os.config.schema import AutoFixConfig
from autofix_os.db.models import (
    AnalysisRun,
    Patch,
    PatchArtifact,
    RepairAttempt,
    RepairTask,
    Repository,
    VerificationCheck,
)
from autofix_os.db.models import (
    Finding as FindingORM,
)
from autofix_os.patching.patcher import apply_unified_diff
from autofix_os.persistence.database import get_session
from autofix_os.repository.git_adapter import create_worktree, remove_worktree
from autofix_os.scanners.broker import ExecutionResult
from autofix_os.scanners.secrets_adapter import SecretsAdapter
from autofix_os.verification.engine import VerificationEngine
from autofix_os.verification.gate import CheckResult, evaluate

SECRET = "sk-abcdefghijklmnopqrstuvwxyz123456"
GOOD_PATCH = f"""--- a/auth.py
+++ b/auth.py
@@ -1 +1 @@
-API_KEY = "{SECRET}"
+API_KEY = None
"""
INEFFECTIVE_PATCH = """--- a/calc.py
+++ b/calc.py
@@ -1,2 +1,3 @@
 def add(a, b):
+    # no functional change
     return a + b
"""


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "verify@autofix.test")
    _git(root, "config", "user.name", "Verifier")
    _git(root, "config", "core.autocrlf", "false")
    (root / "auth.py").write_text(f'API_KEY = "{SECRET}"\n', encoding="utf-8", newline="\n")
    (root / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8", newline="\n")
    tests = root / "tests"
    tests.mkdir()
    (tests / "__init__.py").write_text("", encoding="utf-8", newline="\n")
    (tests / "test_calc.py").write_text(
        "from calc import add\n\ndef test_add():\n    assert add(2, 3) == 5\n",
        encoding="utf-8", newline="\n",
    )
    (root / "pyproject.toml").write_text("[project]\nname='verify-fixture'\n", encoding="utf-8", newline="\n")
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "seed")
    return root


def _seed_attempt(
    db,
    repo_path: Path,
    tmp_path: Path,
    *,
    patch: str = GOOD_PATCH,
    tests: bool = True,
) -> tuple[str, str]:
    if not tests:
        for path in (repo_path / "tests").rglob("*"):
            if path.is_file():
                path.unlink()
        (repo_path / "tests").rmdir()
        _git(repo_path, "add", "-A")
        _git(repo_path, "commit", "-q", "-m", "remove tests")

    config = AutoFixConfig()
    config.scanners.enabled = ["secrets-regex"]
    scan = ScanService(config, tmp_path / "artifacts", adapters=[SecretsAdapter()])
    result = scan.execute_scan(db, repo_path)
    finding = (
        db.query(FindingORM)
        .filter(FindingORM.analysis_run_id == result.run_id)
        .first()
    )
    assert finding is not None, "the fixture secret must produce a finding"
    repo_row = db.query(Repository).filter(Repository.id == finding.repository_id).first()
    assert repo_row is not None
    run = db.query(AnalysisRun).filter(AnalysisRun.id == result.run_id).first()
    assert run is not None

    task = RepairTask(
        finding_id=finding.id,
        analysis_run_id=run.id,
        base_commit_sha=run.base_commit_sha,
        status="verifying",
        current_stage="verifying",
    )
    db.add(task)
    db.flush()
    attempt = RepairAttempt(
        repair_task_id=task.id,
        finding_id=finding.id,
        analysis_run_id=run.id,
        base_commit_sha=run.base_commit_sha,
        status="verifying",
        attempt_number=1,
    )
    db.add(attempt)
    db.flush()

    changed = _changed_files(patch)
    db.add(
        Patch(
            repair_attempt_id=attempt.id,
            diff=patch,
            changed_files=json.dumps(changed),
            validation_status="applied_in_sandbox",
        )
    )
    db.add(
        PatchArtifact(
            repair_attempt_id=attempt.id,
            content_hash=hashlib.sha256(patch.encode()).hexdigest(),
            changed_files=json.dumps(changed),
            diff_ref=None,
            base_commit_sha=run.base_commit_sha,
            status="candidate",
        )
    )
    db.commit()
    return run.id, attempt.id


def _changed_files(patch: str) -> list[str]:
    files: set[str] = set()
    for line in patch.splitlines():
        if line.startswith("+++ b/"):
            files.add(line[6:].strip())
    return sorted(files)


def _engine(tmp_path: Path, config: AutoFixConfig | None = None) -> VerificationEngine:
    cfg = config or AutoFixConfig()
    cfg.scanners.enabled = ["secrets-regex"]
    cfg.sandbox.runtime = "process"
    return VerificationEngine(cfg, tmp_path / "artifacts", tmp_path / "worktrees")


def test_verification_reconstructs_and_reports_verified(repo: Path, tmp_path: Path) -> None:
    with get_session(tmp_path / "state.db") as db:
        run_id, _ = _seed_attempt(db, repo, tmp_path)
        before = _git(repo, "status", "--porcelain").stdout
        outcome = _engine(tmp_path).verify_run(db, run_id)

    detail = [
        (check.check_type, check.status, check.output[:500])
        for check in outcome.attempts[0].checks
    ]
    assert outcome.overall == "verified", detail
    assert outcome.exit_code.value == 0
    attempt = outcome.attempts[0]
    assert attempt.overall == "verified"
    statuses = {check.check_type: check.status for check in attempt.checks}
    assert statuses["patch_integrity"] == "passed"
    assert statuses["base_commit"] == "passed"
    assert statuses["patch_apply"] == "passed"
    assert statuses["unit_tests"] == "passed"
    assert statuses["origin_scanner_rescan"] == "passed"
    assert statuses["secret_rescan"] == "passed"
    # The user's active worktree was never touched.
    assert _git(repo, "status", "--porcelain").stdout == before
    assert f'API_KEY = "{SECRET}"' in (repo / "auth.py").read_text(encoding="utf-8")
    assert not any((tmp_path / "worktrees").glob("autofix-verify-*"))


def test_ineffective_patch_is_rejected(repo: Path, tmp_path: Path) -> None:
    with get_session(tmp_path / "state.db") as db:
        run_id, _ = _seed_attempt(db, repo, tmp_path, patch=INEFFECTIVE_PATCH)
        outcome = _engine(tmp_path).verify_run(db, run_id)

    assert outcome.overall == "rejected"
    assert outcome.exit_code.value == 5
    statuses = {check.check_type: check.status for check in outcome.attempts[0].checks}
    assert statuses["origin_scanner_rescan"] == "failed"
    assert statuses["secret_rescan"] == "failed"


def test_stale_base_is_not_verified(repo: Path, tmp_path: Path) -> None:
    with get_session(tmp_path / "state.db") as db:
        run_id, _ = _seed_attempt(db, repo, tmp_path)
        (repo / "later.txt").write_text("later\n", encoding="utf-8")
        _git(repo, "add", "later.txt")
        _git(repo, "commit", "-q", "-m", "advance")
        outcome = _engine(tmp_path).verify_run(db, run_id)

    assert outcome.overall == "stale"
    statuses = {check.check_type: check.status for check in outcome.attempts[0].checks}
    assert statuses["base_commit"] == "failed"
    assert "patch_apply" not in statuses


def test_checksum_mismatch_is_rejected_before_worktree(repo: Path, tmp_path: Path) -> None:
    with get_session(tmp_path / "state.db") as db:
        run_id, _ = _seed_attempt(db, repo, tmp_path)
        artifact = db.query(PatchArtifact).first()
        assert artifact is not None
        artifact.content_hash = "0" * 64
        db.commit()
        outcome = _engine(tmp_path).verify_run(db, run_id)

    assert outcome.overall == "rejected"
    statuses = {check.check_type: check.status for check in outcome.attempts[0].checks}
    assert statuses == {"patch_integrity": "failed"}


def test_missing_tests_make_behavioral_repair_inconclusive(repo: Path, tmp_path: Path) -> None:
    with get_session(tmp_path / "state.db") as db:
        run_id, _ = _seed_attempt(db, repo, tmp_path, tests=False)
        outcome = _engine(tmp_path).verify_run(db, run_id)

    detail = [
        (check.check_type, check.status, check.output[:500])
        for check in outcome.attempts[0].checks
    ]
    assert outcome.overall == "inconclusive", detail
    statuses = {check.check_type: check.status for check in outcome.attempts[0].checks}
    assert statuses["unit_tests"] == "inconclusive"


def test_not_applicable_required_check_can_be_verified() -> None:
    assert (
        evaluate(
            [
                CheckResult(
                    check_type="syntax",
                    command=None,
                    status="not_applicable",
                    required=True,
                ),
                CheckResult(
                    check_type="tests",
                    command=None,
                    status="passed",
                    required=True,
                ),
            ]
        )
        == "verified"
    )


def _verification_check(outcome, check_type: str):  # noqa: ANN001, ANN202
    return next(check for check in outcome.attempts[0].checks if check.check_type == check_type)


def test_preexisting_failure_is_preexisting_not_fatal(repo: Path, tmp_path: Path) -> None:
    """A red base commit must not make every candidate unverifiable."""
    (repo / "tests" / "test_legacy.py").write_text(
        "def test_pre_existing_failure():\n    assert False, 'failed before the patch'\n",
        encoding="utf-8",
    )
    _git(repo, "add", "tests/test_legacy.py")
    _git(repo, "commit", "-q", "-m", "pre-existing failure")

    with get_session(tmp_path / "state.db") as db:
        run_id, attempt_id = _seed_attempt(db, repo, tmp_path)
        outcome = _engine(tmp_path).verify_run(db, run_id)
        stored = (
            db.query(VerificationCheck)
            .filter(VerificationCheck.repair_attempt_id == attempt_id)
            .all()
        )

    detail = [
        (check.check_type, check.status, check.output[:500])
        for check in outcome.attempts[0].checks
    ]
    assert outcome.overall == "verified", detail
    check = _verification_check(outcome, "unit_tests")
    assert check.status == "passed", check.output
    assert "pre-existing" in check.output
    assert "test_legacy::test_pre_existing_failure" in check.output
    assert "newly failing (0)" in check.output
    # The baseline detail is persisted, not merely reported.
    stored_check = next(row for row in stored if row.check_type == "unit_tests")
    assert "test_legacy::test_pre_existing_failure" in (stored_check.baseline_result or "")


def test_candidate_breaking_a_passing_test_is_rejected(repo: Path, tmp_path: Path) -> None:
    """A failure that is new relative to the base commit must fail the gate."""
    broken = (
        GOOD_PATCH
        + """--- a/calc.py
+++ b/calc.py
@@ -1,2 +1,2 @@
 def add(a, b):
-    return a + b
+    return a - b
"""
    )
    with get_session(tmp_path / "state.db") as db:
        run_id, _ = _seed_attempt(db, repo, tmp_path, patch=broken)
        outcome = _engine(tmp_path).verify_run(db, run_id)

    check = _verification_check(outcome, "unit_tests")
    assert outcome.overall == "rejected"
    assert outcome.exit_code.value == 5
    assert check.status == "failed", check.output
    assert "baseline failing (0)" in check.output
    assert "newly failing (1)" in check.output
    assert "test_calc::test_add" in check.output


def test_unrunnable_baseline_is_inconclusive(repo: Path, tmp_path: Path) -> None:
    """An executor error on the baseline can never produce verified."""
    engine = _engine(tmp_path)
    real = engine.executor
    pytest_calls = {"count": 0}

    class _TimeoutFirstPytest:
        runtime = "process"

        def python_command(self, *args: str) -> list[str]:
            return real.python_command(*args)

        def run(self, command, cwd, timeout, *, writable: bool = False):  # noqa: ANN001
            if "pytest" in command:
                pytest_calls["count"] += 1
                if pytest_calls["count"] == 1:
                    return ExecutionResult(
                        exit_code=124,
                        stdout="",
                        stderr="baseline timed out",
                        timed_out=True,
                        duration_seconds=0.0,
                        command=list(command),
                    )
            return real.run(command, cwd=cwd, timeout=timeout, writable=writable)

    engine.executor = _TimeoutFirstPytest()  # type: ignore[assignment]
    with get_session(tmp_path / "state.db") as db:
        run_id, _ = _seed_attempt(db, repo, tmp_path)
        outcome = engine.verify_run(db, run_id)

    check = _verification_check(outcome, "unit_tests")
    assert outcome.overall == "inconclusive", outcome.to_dict()
    assert check.status == "inconclusive", check.output
    assert "baseline run timed out" in check.output


def test_already_patched_worktree_still_gets_a_baseline(repo: Path, tmp_path: Path) -> None:
    """The repair-service path hands over an already-patched worktree, so the
    baseline is measured on a throwaway checkout of the recorded base commit."""
    (repo / "tests" / "test_legacy.py").write_text(
        "def test_pre_existing_failure():\n    assert False\n", encoding="utf-8"
    )
    _git(repo, "add", "tests/test_legacy.py")
    _git(repo, "commit", "-q", "-m", "pre-existing failure")

    with get_session(tmp_path / "state.db") as db:
        run_id, attempt_id = _seed_attempt(db, repo, tmp_path)
        run = db.query(AnalysisRun).filter(AnalysisRun.id == run_id).first()
        attempt = db.query(RepairAttempt).filter(RepairAttempt.id == attempt_id).first()
        assert run is not None and attempt is not None
        worktree = tmp_path / "autofix-candidate"
        create_worktree(repo, "autofix/candidate-test", worktree, run.base_commit_sha)
        try:
            assert apply_unified_diff(worktree, GOOD_PATCH)
            result = _engine(tmp_path).verify_attempt(
                db,
                attempt,
                patch_diff=GOOD_PATCH,
                existing_worktree=worktree,
                patch_already_applied=True,
            )
        finally:
            remove_worktree(repo, worktree)
            shutil.rmtree(worktree, ignore_errors=True)

    detail = [(check.check_type, check.status, check.output[:500]) for check in result.checks]
    assert result.overall == "verified", detail
    check = next(check for check in result.checks if check.check_type == "unit_tests")
    assert check.status == "passed", check.output
    assert "pre-existing" in check.output
    assert "newly failing (0)" in check.output
    # The throwaway baseline checkout is cleaned up; only the caller's tree remains.
    assert not any((tmp_path / "worktrees").glob("autofix-baseline-*"))
