"""Run records: policy digest, plan versioning, approval digests, command capture.

Spec 14.1 asks for four things the earlier build did not record: the policy a
run executed under, a versioned plan per attempt, the human decision that
covered a specific patch, and the commands that actually ran. These tests pin
the four properties that make the records trustworthy:

* every created run carries a policy digest that is stable for the same policy
  and changes when the policy changes;
* a replan appends a plan version instead of overwriting the failed one;
* an approval covers one exact patch digest, so a different patch is refused;
* a command stores a JSON argv list and a bounded, redacted excerpt.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from autofix_os.application.apply_service import ApplyService
from autofix_os.application.export_service import ExportService
from autofix_os.application.scan_service import ScanService
from autofix_os.config.schema import AutoFixConfig
from autofix_os.db.models import (
    AnalysisRun,
    Artifact,
    AuditEvent,
    CommandRecord,
    Patch,
    PatchArtifact,
    Plan,
    RepairAttempt,
    Repository,
)
from autofix_os.db.models import Finding as FindingORM
from autofix_os.domain.errors import AutoFixError
from autofix_os.domain.exit_codes import ExitCode
from autofix_os.main import app
from autofix_os.orchestration.run_state_machine import (
    RUN_STATE_HISTORY,
    RunState,
    RunStateTracker,
    persist_run_status,
    recorded_states,
)
from autofix_os.persistence.database import get_session
from autofix_os.persistence.run_records import (
    EXCERPT_LIMIT,
    latest_approval,
    latest_plan,
    patch_digest,
    record_approval,
    record_command,
    record_plan,
)
from autofix_os.policy.policy import policy_digest
from autofix_os.scanners.adapter import ScannerStatus, failure_result
from autofix_os.scanners.secrets_adapter import SecretsAdapter

REPO_ROOT = Path(__file__).resolve().parents[2]

SECRET = "AKIAIOSFODNN7EXAMPLE"

PATCH = """diff --git a/app.py b/app.py
--- a/app.py
+++ b/app.py
@@ -1,2 +1,2 @@
 def add(a, b):
-    return a - b
+    return a + b
"""

OTHER_PATCH = PATCH.replace("return a + b", "return a + b + 0")


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)
    return proc.stdout.strip()


def _repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "run-records@autofix.test")
    _git(root, "config", "user.name", "Run Records")
    (root / "auth.py").write_text(f'API_KEY = "{SECRET}"\n', encoding="utf-8", newline="\n")
    (root / "app.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8", newline="\n")
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "seed")
    return root


def _run_row(db, tmp_path: Path, *, policy: str = "p" * 64) -> AnalysisRun:
    repository = Repository(provider="local", display_name="repo", canonical_location=str(tmp_path))
    db.add(repository)
    db.flush()
    run = AnalysisRun(
        repository_id=repository.id,
        base_commit_sha="a" * 40,
        status="completed",
        policy_digest=policy,
    )
    db.add(run)
    db.flush()
    return run


# ---------------------------------------------------------------------------
# (a) policy digest at run creation
# ---------------------------------------------------------------------------


def test_scan_persists_a_stable_policy_digest(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    config = AutoFixConfig()
    expected = policy_digest(config)

    with get_session(tmp_path / "state.db") as db:
        first = ScanService(config, tmp_path / "artifacts", adapters=[SecretsAdapter()]).execute_scan(db, repo)
        second = ScanService(config, tmp_path / "artifacts", adapters=[SecretsAdapter()]).execute_scan(db, repo)

        # Two identically configured runs agree, and both surface the digest.
        assert first.policy_digest == second.policy_digest == expected
        runs = db.query(AnalysisRun).filter(AnalysisRun.repository_id == first.repository_id).all()
        assert {run.policy_digest for run in runs} == {expected}

        # A changed policy changes the digest; the earlier runs keep their own.
        changed = config.model_copy(deep=True)
        changed.policy.allowed_repair_categories = ["formatting"]
        changed_scan = ScanService(
            changed, tmp_path / "artifacts", adapters=[SecretsAdapter()]
        ).execute_scan(db, repo)
        assert changed_scan.policy_digest == policy_digest(changed)
        assert changed_scan.policy_digest != expected


def test_api_scan_persists_a_policy_digest(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("AUTOFIX_DEV_AUTH", "1")
    # The digest is the API's business here, not twelve real scanners.
    monkeypatch.setattr("autofix_os.api.routes.default_scanners", lambda: [])

    repo = _repo(tmp_path)
    client = TestClient(app)
    registered = client.post("/repositories/local", json={"path": str(repo)})
    assert registered.status_code == 200
    response = client.post(f"/repositories/{registered.json()['id']}/scans", json={})
    assert response.status_code == 200

    body = response.json()
    assert body["policy_digest"] is not None
    assert len(body["policy_digest"]) == 64

    from autofix_os.db.session import SessionLocal

    with SessionLocal() as db:
        run = db.query(AnalysisRun).filter(AnalysisRun.id == body["id"]).one()
        assert run.policy_digest == body["policy_digest"]


# ---------------------------------------------------------------------------
# (b) a replan adds a version and keeps the failed plan
# ---------------------------------------------------------------------------


def test_replan_adds_plan_version_two_and_keeps_version_one(tmp_path: Path) -> None:
    db_path = tmp_path / "state.db"
    with get_session(db_path) as db:
        run = _run_row(db, tmp_path)
        run_id = run.id
        first = record_plan(
            db,
            analysis_run_id=run_id,
            repair_attempt_id=None,
            tasks=[{"action": "ruff --fix app.py"}],
            risk_labels=["R0"],
            policy_digest_value=run.policy_digest,
        )
        second = record_plan(
            db,
            analysis_run_id=run_id,
            repair_attempt_id=None,
            tasks=[{"action": "ruff --fix app.py", "note": "second attempt"}],
            risk_labels=["R0", "R1"],
            policy_digest_value=run.policy_digest,
            replan_reason="verification rejected attempt 1",
        )
        assert (first.version, second.version) == (1, 2)
        assert latest_plan(db, run_id).id == second.id

    with get_session(db_path) as db:
        plans = db.query(Plan).filter(Plan.analysis_run_id == run_id).order_by(Plan.version).all()
        assert [plan.version for plan in plans] == [1, 2]
        # The failed plan survives with its own content, untouched.
        assert plans[0].tasks == '[{"action": "ruff --fix app.py"}]'
        assert plans[0].replan_reason is None
        assert plans[0].approval_state == "pending"
        assert plans[1].replan_reason == "verification rejected attempt 1"
        assert json.loads(plans[1].risk_labels) == ["R0", "R1"]
        assert plans[1].approval_state == "pending"


# ---------------------------------------------------------------------------
# (c) an approval covers one exact patch digest
# ---------------------------------------------------------------------------


def _seed_verified_candidate(
    tmp_path: Path,
    db_filename: str = "state.db",
) -> tuple[Path, Path, str]:
    """A git repo plus the rows a *verified* attempt leaves behind."""
    repo = _repo(tmp_path)
    base = _git(repo, "rev-parse", "HEAD")
    db_path = tmp_path / db_filename
    with get_session(db_path) as db:
        repository = Repository(provider="local", display_name="repo", canonical_location=str(repo))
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
            checksum_sha256=patch_digest(PATCH),
            size_bytes=len(PATCH.encode("utf-8")),
        )
        db.add(artifact)
        db.flush()
        db.add(
            PatchArtifact(
                repair_attempt_id=attempt.id,
                content_hash=patch_digest(PATCH),
                diff_ref=artifact.id,
                base_commit_sha=base,
                status="verified",
            )
        )
        return repo, db_path, run.id


def _branch_exists(repo: Path, branch: str) -> bool:
    proc = subprocess.run(
        ["git", "rev-parse", "--verify", f"refs/heads/{branch}"],
        cwd=repo,
        capture_output=True,
    )
    return proc.returncode == 0


def test_approval_for_a_different_patch_digest_is_refused(tmp_path: Path) -> None:
    repo, db_path, run_id = _seed_verified_candidate(tmp_path)
    with get_session(db_path) as db:
        plan = record_plan(
            db,
            analysis_run_id=run_id,
            repair_attempt_id=None,
            tasks=[],
            risk_labels=["R1"],
            policy_digest_value=None,
        )
        # The human approved a *different* patch than the one on disk.
        record_approval(
            db,
            plan,
            action="apply_candidate",
            decision="approved",
            patch_digest_value=patch_digest(OTHER_PATCH),
            approver="operator",
        )

    with get_session(db_path) as db, pytest.raises(AutoFixError) as excinfo:
        ApplyService(AutoFixConfig()).apply_verified_patch(
            db, run_id, new_branch="autofix/mismatch"
        )

    assert "does not match" in str(excinfo.value)
    assert not _branch_exists(repo, "autofix/mismatch")


def test_acceptance_records_an_approval_for_the_exact_patch(tmp_path: Path) -> None:
    repo, db_path, run_id = _seed_verified_candidate(tmp_path)
    with get_session(db_path) as db:
        ApplyService(AutoFixConfig()).apply_verified_patch(
            db, run_id, new_branch="autofix/approved", approver="operator"
        )

        plan = latest_plan(db, run_id)
        assert plan is not None
        assert plan.approval_state == "approved"
        approval = latest_approval(db, plan)
        assert approval is not None
        assert (approval.action, approval.decision) == ("apply_candidate", "approved")
        assert approval.patch_digest == patch_digest(PATCH)
        assert approval.approver == "operator"

    assert _branch_exists(repo, "autofix/approved")


# ---------------------------------------------------------------------------
# (d) commands: JSON argv, redacted bounded excerpt
# ---------------------------------------------------------------------------

def test_command_record_stores_argv_as_json_and_redacts_output(tmp_path: Path) -> None:
    db_path = tmp_path / "state.db"
    token = "ghp_" + "a" * 30
    with get_session(db_path) as db:
        run = _run_row(db, tmp_path)
        run_id = run.id
        record = record_command(
            db,
            analysis_run_id=run_id,
            argv=["ruff", "check", "--fix", token, "app.py"],
            exit_code=1,
            duration_seconds=0.25,
            timeout_seconds=120,
            cwd=str(tmp_path),
            env_profile="sandbox:process",
            stdout="ok " + SECRET + " " + "x" * 5000,
            stderr="boom",
        )
        assert record.status == "failed"
        assert json.loads(record.argv) == ["ruff", "check", "--fix", "[REDACTED]", "app.py"]
        assert record.executable == "ruff"
        assert record.timeout_seconds == 120
        assert record.exit_code == 1
        timeout = record_command(
            db,
            analysis_run_id=run_id,
            argv=["pytest", "-q"],
            exit_code=None,
            timed_out=True,
            timeout_seconds=5,
        )
        assert timeout.status == "timeout"

    with get_session(db_path) as db:
        rows = db.query(CommandRecord).filter(CommandRecord.analysis_run_id == run_id).all()
        assert len(rows) == 2
        excerpt = rows[0].excerpt or ""
        assert SECRET not in excerpt
        assert "AKIA" not in excerpt
        assert len(excerpt) <= EXCERPT_LIMIT + len("\n[truncated]")
        assert excerpt.endswith("[truncated]")


# ---------------------------------------------------------------------------
# (e) the run report carries the digest (spec 15.1)
# ---------------------------------------------------------------------------


def test_run_reports_surface_the_policy_digest(tmp_path: Path) -> None:
    with get_session(tmp_path / "state.db") as db:
        run = _run_row(db, tmp_path)
        run_id = run.id
        service = ExportService(artifacts_dir=tmp_path / "artifacts")

        document = service.generate_json_report(db, run_id)
        assert document["policy_digest"] == run.policy_digest

        markdown = service.generate_markdown_report(db, run_id)
        assert f"Policy digest**: {run.policy_digest}" in markdown

        text = service.generate_text_report(db, run_id)
        assert f"Policy SHA: {run.policy_digest}" in text


# ---------------------------------------------------------------------------
# (f) the digest mismatch is refused with exit code 8, end to end
# ---------------------------------------------------------------------------


def _approve_a_different_patch(db, run_id: str) -> None:
    """Record a human approval for a patch that is *not* the one on disk."""
    plan = record_plan(
        db,
        analysis_run_id=run_id,
        repair_attempt_id=None,
        tasks=[],
        risk_labels=["R1"],
        policy_digest_value=None,
    )
    record_approval(
        db,
        plan,
        action="apply_candidate",
        decision="approved",
        patch_digest_value=patch_digest(OTHER_PATCH),
        approver="operator",
    )


def test_approval_digest_mismatch_reports_exit_code_eight(tmp_path: Path) -> None:
    repo, db_path, run_id = _seed_verified_candidate(tmp_path)
    with get_session(db_path) as db:
        _approve_a_different_patch(db, run_id)

    with get_session(db_path) as db, pytest.raises(AutoFixError) as excinfo:
        ApplyService(AutoFixConfig()).apply_verified_patch(
            db, run_id, new_branch="autofix/mismatch"
        )

    assert excinfo.value.exit_code == ExitCode.APPROVAL_REQUIRED
    assert excinfo.value.exit_code == 8
    assert "does not match" in str(excinfo.value)
    assert not _branch_exists(repo, "autofix/mismatch")


def test_console_entry_point_exits_with_eight_on_a_digest_mismatch(tmp_path: Path) -> None:
    """The refusal reaches the shell as exit code 8, not as a traceback."""
    data_dir = tmp_path / "data"
    config_dir = tmp_path / "config"
    data_dir.mkdir()
    config_dir.mkdir()
    repo, db_path, run_id = _seed_verified_candidate(data_dir, db_filename="autofix.db")
    with get_session(db_path) as db:
        _approve_a_different_patch(db, run_id)

    env = dict(os.environ)
    env["AUTOFIX_DATA_DIR"] = str(data_dir)
    env["AUTOFIX_CONFIG_DIR"] = str(config_dir)
    env["PYTHONPATH"] = os.pathsep.join([str(REPO_ROOT / "src"), env.get("PYTHONPATH", "")]).rstrip(
        os.pathsep
    )

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "autofix_os.cli.main",
            "--yes",
            "accept",
            run_id,
            "--branch",
            "autofix/mismatch",
        ],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )

    assert result.returncode == 8, result.stdout + result.stderr
    assert not _branch_exists(repo, "autofix/mismatch")


# ---------------------------------------------------------------------------
# (g) the SARIF report carries the policy digest
# ---------------------------------------------------------------------------


def test_sarif_report_carries_the_policy_digest(tmp_path: Path) -> None:
    with get_session(tmp_path / "state.db") as db:
        run = _run_row(db, tmp_path)
        run_id = run.id
        service = ExportService(artifacts_dir=tmp_path / "artifacts")

        document = service.generate_sarif(db, run_id)

        assert document["runs"][0]["properties"]["policyDigest"] == run.policy_digest


# ---------------------------------------------------------------------------
# (h) the applied patch must be the one the latest plan approves
# ---------------------------------------------------------------------------


def _add_newer_verified_attempt(db, tmp_path: Path, run_id: str, attempt: RepairAttempt) -> str:
    """A second verified attempt whose patch artifact is the newest one."""
    other = RepairAttempt(
        finding_id=attempt.finding_id,
        analysis_run_id=run_id,
        base_commit_sha=attempt.base_commit_sha,
        status="verified",
    )
    db.add(other)
    db.flush()
    other_file = tmp_path / "artifacts" / "other_patch.txt"
    other_file.parent.mkdir(parents=True, exist_ok=True)
    other_file.write_bytes(OTHER_PATCH.encode("utf-8"))
    other_artifact = Artifact(
        analysis_run_id=run_id,
        repair_attempt_id=other.id,
        artifact_type="verified_patch",
        path=str(other_file),
        checksum_sha256=patch_digest(OTHER_PATCH),
        size_bytes=len(OTHER_PATCH.encode("utf-8")),
    )
    db.add(other_artifact)
    db.flush()
    db.add(
        PatchArtifact(
            repair_attempt_id=other.id,
            content_hash=patch_digest(OTHER_PATCH),
            diff_ref=other_artifact.id,
            base_commit_sha=attempt.base_commit_sha,
            status="verified",
            # Newer than the approved attempt's patch artifact.
            created_at=datetime(2030, 1, 1),
        )
    )
    return other.id


def test_apply_uses_the_latest_plans_attempt_not_the_newest_artifact(tmp_path: Path) -> None:
    repo, db_path, run_id = _seed_verified_candidate(tmp_path)
    with get_session(db_path) as db:
        attempt = db.query(RepairAttempt).filter(RepairAttempt.analysis_run_id == run_id).one()
        _add_newer_verified_attempt(db, tmp_path, run_id, attempt)
        # The latest plan approves the *first* attempt, not the newer one.
        record_plan(
            db,
            analysis_run_id=run_id,
            repair_attempt_id=attempt.id,
            tasks=[],
            risk_labels=["R1"],
            policy_digest_value=None,
        )

    with get_session(db_path) as db:
        ApplyService(AutoFixConfig()).apply_verified_patch(
            db, run_id, new_branch="autofix/planned"
        )

    blob = subprocess.run(
        ["git", "show", "autofix/planned:app.py"], cwd=repo, capture_output=True
    ).stdout
    assert blob == b"def add(a, b):\n    return a + b\n"
    assert b"+ 0" not in blob


def test_apply_refuses_a_patch_the_latest_plan_does_not_cover(tmp_path: Path) -> None:
    repo, db_path, run_id = _seed_verified_candidate(tmp_path)
    with get_session(db_path) as db:
        attempt = db.query(RepairAttempt).filter(RepairAttempt.analysis_run_id == run_id).one()
        _add_newer_verified_attempt(db, tmp_path, run_id, attempt)
        empty_attempt = RepairAttempt(
            finding_id=attempt.finding_id,
            analysis_run_id=run_id,
            base_commit_sha=attempt.base_commit_sha,
            status="diagnosing",
        )
        db.add(empty_attempt)
        db.flush()
        # The latest plan approves an attempt that never produced a patch.
        record_plan(
            db,
            analysis_run_id=run_id,
            repair_attempt_id=empty_attempt.id,
            tasks=[],
            risk_labels=["R1"],
            policy_digest_value=None,
        )

    with get_session(db_path) as db, pytest.raises(AutoFixError) as excinfo:
        ApplyService(AutoFixConfig()).apply_verified_patch(
            db, run_id, new_branch="autofix/unplanned"
        )

    assert excinfo.value.exit_code == ExitCode.APPROVAL_REQUIRED
    assert "different attempt" in str(excinfo.value)
    assert not _branch_exists(repo, "autofix/unplanned")


# ---------------------------------------------------------------------------
# (i) the run's state history is persisted in the audit chain
# ---------------------------------------------------------------------------


def test_run_state_history_is_persisted_as_an_audit_event(tmp_path: Path) -> None:
    with get_session(tmp_path / "state.db") as db:
        run = _run_row(db, tmp_path)
        run_id = run.id

        tracker = RunStateTracker(RunState.TRIAGE)
        tracker.advance(RunState.PLAN)
        tracker.advance(RunState.APPLY_CANDIDATE)
        tracker.advance(RunState.VERIFY)
        tracker.advance(RunState.REJECTED)

        assert persist_run_status(db, run, tracker) is None

        events = (
            db.query(AuditEvent).filter(AuditEvent.event_type == RUN_STATE_HISTORY).all()
        )
        assert len(events) == 1
        details = json.loads(events[0].details)
        # Only the states the walk really performed are recorded.
        assert details["state_history"] == [
            "triage",
            "plan",
            "apply_candidate",
            "verify",
            "rejected",
        ]
        assert details["final_state"] == "rejected"

    # The coarse run status is untouched: a rejection is not a completed run.
    with get_session(tmp_path / "state.db") as db:
        assert db.get(AnalysisRun, run_id).status == "completed"


# ---------------------------------------------------------------------------
# (j) the scan flow records the states it really performs
# ---------------------------------------------------------------------------


def test_the_scan_records_the_states_it_really_performs(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    config = AutoFixConfig()
    with get_session(tmp_path / "state.db") as db:
        scan = ScanService(
            config,
            tmp_path / "artifacts",
            adapters=[SecretsAdapter()],
        ).execute_scan(db, repo)
        run_id = scan.run_id

        events = db.query(AuditEvent).filter(AuditEvent.event_type == RUN_STATE_HISTORY).all()
        assert len(events) == 1
        details = json.loads(events[0].details)
        # Only the stages the scan flow really performed: no plan, no verify.
        assert details["state_history"] == [
            "created",
            "precheck",
            "discover",
            "baseline_scan",
        ]

        # The repair flow continues that walk instead of replaying it.
        prior = recorded_states(db, run_id)
        assert [state.value for state in prior] == [
            "created",
            "precheck",
            "discover",
            "baseline_scan",
        ]
        tracker = RunStateTracker.resume(prior)
        assert tracker.state_history == [
            "created",
            "precheck",
            "discover",
            "baseline_scan",
            "triage",
        ]


def test_a_run_without_a_recorded_scan_walk_starts_at_triage(tmp_path: Path) -> None:
    with get_session(tmp_path / "state.db") as db:
        run = _run_row(db, tmp_path)
        tracker = RunStateTracker.resume(recorded_states(db, run.id))
        assert tracker.state_history == ["triage"]


def test_a_scan_stops_at_its_wall_clock_budget_and_names_what_it_skipped(
    tmp_path: Path,
) -> None:
    """A scan must reach a terminal state, even when a tool is slow.

    The per-scanner budget bounds one tool; the run's own wall-clock budget
    bounds the run. When the budget is spent the remaining scanners are
    recorded as not run, so the report says what did not happen instead of
    waiting for a tool that never comes back.
    """
    repo = _repo(tmp_path)
    config = AutoFixConfig()
    config.resources.wall_clock_timeout_seconds = 1
    config.sandbox.runtime = "process"

    class _BudgetBurner:
        """A scanner that outlives the run's budget."""

        name = "burner"
        spec = SimpleNamespace(
            display_name="Budget Burner",
            category="lint",
            capabilities=(),
            requires_network=False,
            supported=True,
        )

        def is_available(self) -> bool:
            return True

        def run(self, repo_path: str, timeout: int = 300, *, languages: Any = None) -> Any:
            time.sleep(1.2)
            return failure_result(
                self.name,
                status=ScannerStatus.TIMED_OUT,
                error="the tool was still running when the budget ran out",
                reason="timeout",
                command=["burner"],
            )

    class _NeverRuns:
        """A scanner that must not run once the budget is spent."""

        name = "never-runs"
        spec = SimpleNamespace(
            display_name="Never Runs",
            category="lint",
            capabilities=(),
            requires_network=False,
            supported=True,
        )

        def is_available(self) -> bool:
            return True

        def run(self, repo_path: str, timeout: int = 300, *, languages: Any = None) -> Any:
            raise AssertionError("a scanner must not run once the run's budget is spent")

    with get_session(tmp_path / "state.db") as db:
        result = ScanService(
            config,
            tmp_path / "artifacts",
            adapters=[_BudgetBurner(), _NeverRuns()],
        ).execute_scan(db, repo)

    assert result.status == "incomplete"
    assert "never-runs" in result.scanners_not_run
    assert any("wall-clock budget" in gap for gap in result.gaps)
    assert result.exit_code == ExitCode.SCANNER_OR_CHECK_FAILURE
