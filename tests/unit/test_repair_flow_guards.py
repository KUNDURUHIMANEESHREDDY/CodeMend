"""R1: the repair flow walks its guarded edges with a context.

The repair flow produces a candidate patch in a disposable worktree and
verifies it independently. Every edge it crosses is guarded (RepoFixOS
section 6): the policy in force, the sandbox it runs in and the base commit
it planned against are re-verified at the instant of the crossing, so a
policy revoked mid-run, a sandbox that went away or a branch that moved
stops the repair with a named reason instead of continuing on stale
evidence.

The candidate edge itself does not touch the operator's branch: it builds a
patch in the disposable worktree and the acceptance stays a separate,
explicit, operator-approved step.
"""

from __future__ import annotations

import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from autofix_os.application import repair_service as repair_service_module
from autofix_os.application.repair_service import RepairService, _effective_mode
from autofix_os.application.scan_service import ScanService
from autofix_os.config.schema import AutoFixConfig
from autofix_os.db.models import AnalysisRun, AuditEvent, Repository
from autofix_os.db.models import Finding as FindingORM
from autofix_os.domain.errors import AutoFixError
from autofix_os.domain.exit_codes import ExitCode
from autofix_os.llm.llm import NO_MODEL_PROVIDER
from autofix_os.orchestration.run_state_machine import (
    AGENT,
    MODE_ASSIST,
    MODE_SAFE_AUTO,
    RUN_TRANSITION_REFUSED,
    RunState,
    RunStateTracker,
    TransitionContext,
)
from autofix_os.persistence.database import get_session
from autofix_os.policy.policy import policy_digest


def _git(repo: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True
    )
    return completed.stdout.strip()


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    """A repository with one fixable finding (an unused import)."""
    path = tmp_path / "repo"
    path.mkdir()
    _git(path, "init", "-q")
    _git(path, "config", "user.email", "guards@autofix.test")
    _git(path, "config", "user.name", "Guards")
    (path / "app.py").write_text(
        "import os\n\n\ndef value():\n    return 1\n", encoding="utf-8"
    )
    (path / "pyproject.toml").write_text(
        "[project]\nname='guards-fixture'\nversion='0.1.0'\n", encoding="utf-8"
    )
    tests = path / "tests"
    tests.mkdir()
    (tests / "__init__.py").write_text("", encoding="utf-8")
    (tests / "test_app.py").write_text(
        "from app import value\n\ndef test_value():\n    assert value() == 1\n",
        encoding="utf-8",
    )
    _git(path, "add", ".")
    _git(path, "commit", "-q", "-m", "seed")
    return path


def _config() -> AutoFixConfig:
    config = AutoFixConfig()
    config.scanners.enabled = ["ruff"]
    config.sandbox.runtime = "process"
    config.policy.allowed_repair_categories = ["lint", "code_quality"]
    # No model: the deterministic fixer is the only patch source, so the walk
    # needs no provider and is reproducible.
    config.llm.provider = NO_MODEL_PROVIDER
    config.llm.data_sharing_consent = False
    return config


def _scan(
    db: Session, repo: Path, config: AutoFixConfig, tmp_path: Path
) -> tuple[str, str]:
    """Scan the fixture and return ``(run_id, finding_id)``."""
    scan = ScanService(config, tmp_path / "artifacts").execute_scan(db, repo)
    finding = (
        db.query(FindingORM).filter(FindingORM.analysis_run_id == scan.run_id).first()
    )
    assert finding is not None, "the fixture must produce a ruff finding"
    return scan.run_id, finding.id


def _service(config: AutoFixConfig, tmp_path: Path) -> RepairService:
    return RepairService(config, tmp_path / "artifacts", tmp_path / "worktrees")


def _refusal_events(db: Session) -> list[AuditEvent]:
    return (
        db.query(AuditEvent)
        .filter(AuditEvent.event_type == RUN_TRANSITION_REFUSED)
        .all()
    )


@pytest.fixture()
def captured_contexts(monkeypatch: pytest.MonkeyPatch) -> list[TransitionContext | None]:
    """Record the context the repair flow hands to the run walk."""
    seen: list[TransitionContext | None] = []

    class _RecordingTracker(RunStateTracker):
        @classmethod
        def resume(
            cls,
            prior: Sequence[RunState],
            *,
            context: TransitionContext | None = None,
        ) -> RunStateTracker:
            seen.append(context)
            return super().resume(prior, context=context)

    monkeypatch.setattr(repair_service_module, "RunStateTracker", _RecordingTracker)
    return seen


def test_the_effective_mode_is_the_one_the_cli_resolved() -> None:
    """The CLI resolves ``--mode`` into an internal mode the scan records."""
    assert _effective_mode("propose") == MODE_ASSIST
    assert _effective_mode("autofix") == MODE_SAFE_AUTO
    # A run that records no executable mode is repaired with assist
    # semantics: a candidate in a disposable worktree, acceptance separate.
    assert _effective_mode("report") == MODE_ASSIST
    assert _effective_mode(None) == MODE_ASSIST


def test_the_repair_flow_crosses_the_guarded_edges_with_a_context(
    tmp_path: Path,
    repo: Path,
    captured_contexts: list[TransitionContext | None],
) -> None:
    """The walk is guarded: the edges carry the live evidence, not adjacency."""
    config = _config()
    with get_session(tmp_path / "state.db") as db:
        run_id, finding_id = _scan(db, repo, config, tmp_path)
        run = db.query(AnalysisRun).filter(AnalysisRun.id == run_id).first()
        assert run is not None

        result = _service(config, tmp_path).execute_repair_for_finding(
            db, run_id=run_id, finding_id=finding_id
        )

    assert result.status == "verified", result.summary
    # The guarded part of the walk: plan -> apply_candidate -> verify ->
    # accepted_candidate.
    assert result.state_history[-4:] == [
        "plan",
        "apply_candidate",
        "verify",
        "accepted_candidate",
    ]

    assert len(captured_contexts) == 1
    context = captured_contexts[0]
    assert context is not None, "the walk must be guarded, not adjacency-only"
    assert context.role == AGENT
    assert context.mode == MODE_ASSIST
    # The live policy, not the one the run recorded.
    assert context.policy_digest == policy_digest(config)
    assert context.policy_version
    assert context.policy_summary
    # The sandbox probe this flow already ran, reused.
    assert context.sandbox_available is True
    # The base commit the run planned against, and the branch as it is now.
    assert context.expected_base_commit == run.base_commit_sha
    assert context.base_commit == _git(repo, "rev-parse", "HEAD")
    # The run's own record of the evidence it planned under.
    assert context.approval is not None
    assert context.approval.policy_digest == run.policy_digest


def test_a_policy_revoked_after_the_run_started_refuses_the_apply_edge(
    tmp_path: Path, repo: Path
) -> None:
    """The policy in force must still be the policy the run planned under."""
    config = _config()
    with get_session(tmp_path / "state.db") as db:
        run_id, finding_id = _scan(db, repo, config, tmp_path)
        recorded = policy_digest(config)

        # The policy changes after the run started.
        config.policy.allowed_repair_categories = ["lint", "code_quality", "security"]
        assert policy_digest(config) != recorded

        with pytest.raises(AutoFixError) as caught:
            _service(config, tmp_path).execute_repair_for_finding(
                db, run_id=run_id, finding_id=finding_id
            )

        error = caught.value
        assert "policy_changed" in str(error)
        assert error.exit_code == ExitCode.APPROVAL_REQUIRED

        # The refusal is on the record, not a silent stop.
        events = _refusal_events(db)
        assert len(events) == 1
        assert '"reason": "policy_changed"' in (events[0].details or "")


def test_an_unavailable_sandbox_refuses_the_apply_edge(
    tmp_path: Path, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The sandbox evidence is re-checked at the edge, not assumed."""
    config = _config()
    original = RepairService._transition_context

    def _unavailable(
        self: RepairService,
        db: Session,
        run: AnalysisRun,
        repo: Repository,
        *,
        sandbox_available: bool,
    ) -> TransitionContext:
        # The sandbox went away between the preflight and the edge.
        return original(self, db, run, repo, sandbox_available=False)

    monkeypatch.setattr(RepairService, "_transition_context", _unavailable)

    with get_session(tmp_path / "state.db") as db:
        run_id, finding_id = _scan(db, repo, config, tmp_path)
        with pytest.raises(AutoFixError) as caught:
            _service(config, tmp_path).execute_repair_for_finding(
                db, run_id=run_id, finding_id=finding_id
            )

        error = caught.value
        assert "sandbox_unavailable" in str(error)
        assert error.exit_code == ExitCode.SANDBOX_OR_PERMISSION_UNAVAILABLE

        events = _refusal_events(db)
        assert len(events) == 1
        assert '"reason": "sandbox_unavailable"' in (events[0].details or "")


def test_a_moved_base_commit_refuses_the_apply_edge(
    tmp_path: Path, repo: Path
) -> None:
    """A branch that moved after the run started invalidates the candidate."""
    config = _config()
    with get_session(tmp_path / "state.db") as db:
        run_id, finding_id = _scan(db, repo, config, tmp_path)

        # The operator commits after the run started: the branch moved.
        (repo / "app.py").write_text(
            "import os\n\n\ndef value():\n    return 2\n", encoding="utf-8"
        )
        _git(repo, "add", ".")
        _git(repo, "commit", "-q", "-m", "move on")

        with pytest.raises(AutoFixError) as caught:
            _service(config, tmp_path).execute_repair_for_finding(
                db, run_id=run_id, finding_id=finding_id
            )

        error = caught.value
        assert "base_commit_moved" in str(error)
        assert error.exit_code == ExitCode.REPAIR_UNVERIFIED_OR_REJECTED

        events = _refusal_events(db)
        assert len(events) == 1
        assert '"reason": "base_commit_moved"' in (events[0].details or "")


def test_the_ordinary_repair_still_completes(tmp_path: Path, repo: Path) -> None:
    """Nothing about the guarded edges changes a repair that is still valid."""
    config = _config()
    worktrees = tmp_path / "worktrees"
    before_head = _git(repo, "rev-parse", "HEAD")

    with get_session(tmp_path / "state.db") as db:
        run_id, finding_id = _scan(db, repo, config, tmp_path)
        result = _service(config, tmp_path).execute_repair_for_finding(
            db, run_id=run_id, finding_id=finding_id
        )

        assert result.status == "verified", result.summary
        assert result.exit_code == ExitCode.SUCCESS
        assert "-import os" in result.patch_diff
        assert any(check["status"] == "passed" for check in result.verification_checks)
        # No refusal was recorded: the evidence held.
        assert _refusal_events(db) == []

    # The operator's branch was never touched, and the worktree is gone.
    assert _git(repo, "rev-parse", "HEAD") == before_head
    assert "import os" in (repo / "app.py").read_text(encoding="utf-8")
    assert not any(worktrees.iterdir())
