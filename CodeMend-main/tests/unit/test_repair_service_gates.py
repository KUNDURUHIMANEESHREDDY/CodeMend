"""The repair service's no-model gate: the deterministic fixers still run.

``--no-model`` means "no model output exists". The service must therefore
neither fabricate a diagnosis nor a plan, and it must not stop *before* the
deterministic fixers have run: a fixable finding is repaired by the fixer
alone, and only a finding that no fixer applies to ends as a named
non-repair -- the executor's ``NO_DETERMINISTIC_FIXER_REASON``, reused
verbatim rather than duplicated here.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from autofix_os.application.repair_service import RepairService
from autofix_os.config.schema import AutoFixConfig
from autofix_os.db.models import (
    AnalysisRun,
    RepairAttempt,
    RepairTask,
    Repository,
)
from autofix_os.db.models import (
    Finding as FindingORM,
)
from autofix_os.domain.exit_codes import ExitCode
from autofix_os.llm.llm import NO_MODEL_PROVIDER, FakeLLMProvider
from autofix_os.orchestration.repair_executor import NO_DETERMINISTIC_FIXER_REASON
from autofix_os.persistence.database import get_session


def _git(repo: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True
    )
    return completed.stdout.strip()


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    """A repository with one fixable file and one no-fixer file."""
    path = tmp_path / "repo"
    path.mkdir()
    _git(path, "init", "-q")
    _git(path, "config", "user.email", "gates@autofix.test")
    _git(path, "config", "user.name", "Gates")
    # The unused import is what the deterministic ruff fixer repairs.
    (path / "app.py").write_text("import os\n\n\ndef value():\n    return 1\n", encoding="utf-8")
    # No fixer applies to a markdown file.
    (path / "NOTES.md").write_text("# Notes\n", encoding="utf-8")
    _git(path, "add", ".")
    _git(path, "commit", "-q", "-m", "seed")
    return path


def _no_model_config() -> AutoFixConfig:
    """The configuration ``--no-model`` resolves to."""
    config = AutoFixConfig()
    config.llm.provider = NO_MODEL_PROVIDER
    config.llm.data_sharing_consent = False
    config.sandbox.runtime = "process"
    config.policy.allowed_repair_categories = ["lint", "code_quality"]
    return config


def _seed(db: object, repo: Path, *, file_path: str) -> tuple[str, str]:
    repository = Repository(
        provider="local",
        display_name="gates-fixture",
        canonical_location=str(repo),
        status="active",
    )
    db.add(repository)
    db.flush()
    run = AnalysisRun(
        repository_id=repository.id,
        base_commit_sha=_git(repo, "rev-parse", "HEAD"),
        status="completed",
    )
    db.add(run)
    db.flush()
    finding = FindingORM(
        repository_id=repository.id,
        analysis_run_id=run.id,
        fingerprint=f"fp-{file_path}",
        category="lint",
        rule_id="F401",
        title="Unused import",
        severity="medium",
        confidence="high",
        status="discovered",
        source_scanner="ruff",
        file_path=file_path,
    )
    db.add(finding)
    db.flush()
    db.commit()
    return run.id, finding.id


def test_no_model_repair_still_runs_the_deterministic_fixer(
    tmp_path: Path,
    repo: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No model output, but the fixer still repairs the finding."""

    def _explode(*args: object, **kwargs: object) -> None:
        raise AssertionError("the test double must not be reachable under --no-model")

    monkeypatch.setattr(FakeLLMProvider, "__init__", _explode)

    config = _no_model_config()
    with get_session(tmp_path / "state.db") as db:
        run_id, finding_id = _seed(db, repo, file_path="app.py")
        service = RepairService(
            config=config,
            artifacts_dir=tmp_path / "artifacts",
            worktrees_dir=tmp_path / "worktrees",
        )
        result = service.execute_repair_for_finding(
            db, run_id=run_id, finding_id=finding_id
        )

    # The fixer ran: the candidate patch removes the unused import. A removal
    # diff necessarily names the removed line, so the intent is expressed as
    # "the import is dropped", not "the string never appears".
    assert "-import os" in result.patch_diff
    assert "+import os" not in result.patch_diff
    assert "app.py" in result.patch_diff
    # A deterministic patch is not a named non-repair.
    assert result.status != "unresolved"
    assert result.summary != NO_DETERMINISTIC_FIXER_REASON


def test_no_model_without_a_deterministic_fixer_is_a_named_non_repair(
    tmp_path: Path,
    repo: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No fixer applies: the outcome is the executor's named reason."""

    def _explode(*args: object, **kwargs: object) -> None:
        raise AssertionError("the test double must not be reachable under --no-model")

    monkeypatch.setattr(FakeLLMProvider, "__init__", _explode)

    config = _no_model_config()
    with get_session(tmp_path / "state.db") as db:
        run_id, finding_id = _seed(db, repo, file_path="NOTES.md")
        service = RepairService(
            config=config,
            artifacts_dir=tmp_path / "artifacts",
            worktrees_dir=tmp_path / "worktrees",
        )
        result = service.execute_repair_for_finding(
            db, run_id=run_id, finding_id=finding_id
        )

        assert result.status == "unresolved"
        assert result.summary == NO_DETERMINISTIC_FIXER_REASON
        assert result.exit_code == ExitCode.REPAIR_UNVERIFIED_OR_REJECTED
        assert result.patch_diff == ""

        task = db.query(RepairTask).filter(RepairTask.finding_id == finding_id).first()
        assert task is not None
        assert task.outcome_reason == NO_DETERMINISTIC_FIXER_REASON

        attempt = (
            db.query(RepairAttempt)
            .filter(RepairAttempt.repair_task_id == task.id)
            .first()
        )
        assert attempt is not None
        # The recorded diagnosis says model assistance did not run; it is not
        # fabricated model output dressed as a real diagnosis.
        assert json.loads(attempt.diagnosis or "{}")["assessment"] == "not_run"
