"""The live repair flow must reach REPLAN, and keep the failure that caused it.

Spec 14.1 / section 6: a rejected candidate with attempt budget left is
replanned rather than discarded, and the failed plan must survive. This test
drives the real ``RepairService`` walk (worktree, ruff patch generation, plan and
command records) and replaces only the verification gate's verdict, exactly the
state the real gate would write for a rejection.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

from autofix_os.application import repair_service as repair_service_module
from autofix_os.application.repair_service import RepairService
from autofix_os.config.schema import AutoFixConfig
from autofix_os.db.models import (
    AnalysisRun,
    CommandRecord,
    Plan,
    RepairAttempt,
    Repository,
)
from autofix_os.db.models import Finding as FindingORM
from autofix_os.persistence.database import get_session
from autofix_os.policy.policy import policy_digest

REJECTION = "the focused test failed against the candidate"


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)
    return proc.stdout.strip()


def _repo(tmp_path: Path) -> tuple[Path, str]:
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "replan@autofix.test")
    _git(root, "config", "user.name", "Replan")
    (root / "app.py").write_text(
        "import os\n\n\ndef value():\n    return 1\n", encoding="utf-8", newline="\n"
    )
    (root / "pyproject.toml").write_text(
        "[project]\nname='replan-fixture'\nversion='0.1.0'\n", encoding="utf-8", newline="\n"
    )
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "seed")
    return root, _git(root, "rev-parse", "HEAD")


class _RejectingVerifier:
    """Stands in for ``VerificationEngine`` and persists what it would persist."""

    def __init__(self, **_: object) -> None:
        pass

    def verify_attempt(self, db, attempt, **_: object) -> SimpleNamespace:
        attempt.status = "rejected"
        attempt.result_summary = REJECTION
        db.commit()
        return SimpleNamespace(overall="rejected", summary=REJECTION, checks=[])


def test_live_flow_reaches_replan_and_preserves_the_rejected_plan(
    monkeypatch, tmp_path: Path
) -> None:
    repo, base = _repo(tmp_path)
    monkeypatch.setattr(repair_service_module, "VerificationEngine", _RejectingVerifier)

    config = AutoFixConfig()
    # The deterministic test double is an explicit opt-in. This flow needs a
    # model-produced plan (and therefore a plan row) to replan, so it asks for
    # one instead of inheriting the "no model" default.
    config.llm.provider = "mock"
    config.sandbox.runtime = "process"
    config.policy.allowed_repair_categories = ["lint", "code_quality"]

    with get_session(tmp_path / "state.db") as db:
        repository = Repository(
            provider="local", display_name="repo", canonical_location=str(repo)
        )
        db.add(repository)
        db.flush()
        run = AnalysisRun(
            repository_id=repository.id, base_commit_sha=base, status="completed", run_type="scan"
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
        run_id = run.id
        finding_id = finding.id

        service = RepairService(config, tmp_path / "artifacts", tmp_path / "worktrees")
        result = service.execute_repair_for_finding(db, run_id=run_id, finding_id=finding_id)

        # The walk: the run resumes at triage, tries one candidate, the gate
        # rejects it, the flow replans and returns to plan.
        assert result.state_history == [
            "triage",
            "plan",
            "apply_candidate",
            "verify",
            "rejected",
            "replan",
            "plan",
        ], result.state_history
        assert result.status == "replan"
        assert result.replan_count == 1
        assert result.plan_version == 2
        # The failure is still visible after the replan, not relabelled.
        assert result.state_history.index("rejected") < result.state_history.index("replan")

        # The rejected attempt survives; the flow did not delete it to replan.
        attempts = db.query(RepairAttempt).filter(RepairAttempt.analysis_run_id == run_id).all()
        assert len(attempts) == 1
        assert attempts[0].status == "rejected"

        # Version 1 is the failed plan and is untouched; version 2 explains why.
        plans = db.query(Plan).filter(Plan.analysis_run_id == run_id).order_by(Plan.version).all()
        assert [plan.version for plan in plans] == [1, 2]
        assert plans[0].replan_reason is None
        assert plans[0].approval_state == "pending"
        assert isinstance(json.loads(plans[0].tasks), list) and json.loads(plans[0].tasks)
        assert "verification rejected attempt 1" in (plans[1].replan_reason or "")
        assert REJECTION in (plans[1].replan_reason or "")

        # The formatter calls are recorded as commands, argv as a JSON list.
        commands = db.query(CommandRecord).filter(CommandRecord.analysis_run_id == run_id).all()
        ruff = [row for row in commands if json.loads(row.argv)[0] == "ruff"]
        assert ruff, "the live flow's ruff invocations must be recorded"
        assert {json.loads(row.argv)[1] for row in ruff} == {"check", "format"}
        assert all(row.status in ("completed", "failed", "timeout") for row in ruff)

        # Policy digest: healed onto the run and on both plan versions.
        digest = policy_digest(config)
        assert db.get(AnalysisRun, run_id).policy_digest == digest
        assert {plan.policy_digest for plan in plans} == {digest}
