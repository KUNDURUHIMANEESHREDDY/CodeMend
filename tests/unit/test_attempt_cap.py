"""The attempt cap must be a real stopping rule.

``attempt_number`` was a literal ``1``, so the REPLAN gate
``attempt_number < attempt_cap`` never blocked: every rejected attempt
appended another plan version and the walk never stopped. These tests pin
the repaired contract: the attempt number is derived from the attempts the
task already has, the cap ends the walk as a named rejection without
appending a plan version, and a budget of two still replans once.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from autofix_os.application import repair_service as repair_service_module
from autofix_os.application.repair_service import RepairService
from autofix_os.config.schema import AutoFixConfig
from autofix_os.db.models import (
    AnalysisRun,
    Plan,
    RepairAttempt,
    RepairTask,
    Repository,
)
from autofix_os.db.models import (
    Finding as FindingORM,
)
from autofix_os.persistence.database import get_session

REJECTION = "the focused test failed against the candidate"


def _git(repo: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True
    )
    return completed.stdout.strip()


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    """A repository with one ruff-fixable file."""
    path = tmp_path / "repo"
    path.mkdir()
    _git(path, "init", "-q")
    _git(path, "config", "user.email", "cap@autofix.test")
    _git(path, "config", "user.name", "Cap")
    # The unused import is what the deterministic ruff fixer repairs.
    (path / "app.py").write_text("import os\n\n\ndef value():\n    return 1\n", encoding="utf-8")
    _git(path, "add", ".")
    _git(path, "commit", "-q", "-m", "seed")
    return path


class _RejectingVerifier:
    """Stands in for ``VerificationEngine`` and persists what it would persist."""

    def __init__(self, **_: Any) -> None:
        pass

    def verify_attempt(self, db: Any, attempt: Any, **_: Any) -> SimpleNamespace:
        attempt.status = "rejected"
        attempt.result_summary = REJECTION
        db.commit()
        return SimpleNamespace(overall="rejected", summary=REJECTION, checks=[])


def _config() -> AutoFixConfig:
    config = AutoFixConfig()
    # The deterministic test double is an explicit opt-in: this flow needs a
    # model-produced plan (and therefore a plan row) to replan.
    config.llm.provider = "mock"
    config.sandbox.runtime = "process"
    config.policy.allowed_repair_categories = ["lint", "code_quality"]
    return config


def _seed(db: Any, repo: Path, *, attempt_cap: int) -> tuple[str, str]:
    """Seed a run, a finding and a task with the given attempt budget."""
    repository = Repository(
        provider="local",
        display_name="cap-fixture",
        canonical_location=str(repo),
        status="active",
    )
    db.add(repository)
    db.flush()
    run = AnalysisRun(
        repository_id=repository.id,
        base_commit_sha=_git(repo, "rev-parse", "HEAD"),
        status="completed",
        run_type="scan",
    )
    db.add(run)
    db.flush()
    finding = FindingORM(
        repository_id=repository.id,
        analysis_run_id=run.id,
        fingerprint="fp-lint",
        category="lint",
        rule_id="F401",
        title="unused import",
        severity="low",
        confidence="high",
        source_scanner="ruff",
        status="discovered",
        file_path="app.py",
    )
    db.add(finding)
    db.flush()
    task = RepairTask(
        finding_id=finding.id,
        analysis_run_id=run.id,
        base_commit_sha=run.base_commit_sha,
        status="queued",
        attempt_cap=attempt_cap,
    )
    db.add(task)
    db.commit()
    return run.id, finding.id


def _repair(
    db: Any,
    tmp_path: Path,
    repo: Path,
    *,
    attempt_cap: int,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(repair_service_module, "VerificationEngine", _RejectingVerifier)
    run_id, finding_id = _seed(db, repo, attempt_cap=attempt_cap)
    service = RepairService(
        _config(), tmp_path / "artifacts", tmp_path / "worktrees"
    )
    return service.execute_repair_for_finding(
        db, run_id=run_id, finding_id=finding_id
    )


def test_the_attempt_cap_ends_the_walk_without_a_new_plan(
    tmp_path: Path,
    repo: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """At the cap the candidate is rejected and no plan version is appended."""
    with get_session(tmp_path / "state.db") as db:
        result = _repair(db, tmp_path, repo, attempt_cap=1, monkeypatch=monkeypatch)

        assert result.status == "rejected", result.summary
        assert "replan" not in result.state_history
        assert result.replan_count == 0

        # The failed plan is preserved and nothing is appended to it.
        plans = db.query(Plan).all()
        assert [plan.version for plan in plans] == [1]

        task = db.query(RepairTask).filter(RepairTask.status != "queued").first()
        assert task is not None
        assert task.outcome_reason
        assert "cap" in task.outcome_reason.lower()


def test_a_budget_of_two_still_replans_once(
    tmp_path: Path,
    repo: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With budget left, the rejection is replanned and version 2 is appended."""
    with get_session(tmp_path / "state.db") as db:
        result = _repair(db, tmp_path, repo, attempt_cap=2, monkeypatch=monkeypatch)

        assert result.status == "replan", result.summary
        assert result.replan_count == 1
        assert result.plan_version == 2

        plans = db.query(Plan).order_by(Plan.version).all()
        assert [plan.version for plan in plans] == [1, 2]
        assert plans[0].replan_reason is None
        assert "verification rejected attempt 1" in (plans[1].replan_reason or "")


def test_the_attempt_number_follows_the_persisted_attempts(
    tmp_path: Path,
    repo: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A second attempt on the same task is numbered 2, not 1 again."""
    monkeypatch.setattr(repair_service_module, "VerificationEngine", _RejectingVerifier)
    with get_session(tmp_path / "state.db") as db:
        run_id, finding_id = _seed(db, repo, attempt_cap=3)
        service = RepairService(
            _config(), tmp_path / "artifacts", tmp_path / "worktrees"
        )
        service.execute_repair_for_finding(db, run_id=run_id, finding_id=finding_id)
        service.execute_repair_for_finding(db, run_id=run_id, finding_id=finding_id)

        attempts = (
            db.query(RepairAttempt)
            .filter(RepairAttempt.analysis_run_id == run_id)
            .order_by(RepairAttempt.attempt_number)
            .all()
        )
        assert [attempt.attempt_number for attempt in attempts] == [1, 2]
