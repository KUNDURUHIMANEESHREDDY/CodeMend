"""The CLI repair path degrades when the provider breaks the output contract.

``ProviderContractError`` means "the provider's output may not be used: take
the deterministic path and say why". The HTTP repair path
(``orchestration/repair_executor.py``) already does that; the CLI path
(``application/repair_service.py``) calls the same engines, so a contract
violation used to abort the repair instead of degrading it.

These tests drive the real repair flow with a provider whose completion breaks
the contract, and assert that the repair ends as an explicit outcome: nothing
raises, the attempt names the reason, the deterministic fixer produced the
patch, and the plan row is still written.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session

from autofix_os.application.repair_service import RepairResult, RepairService
from autofix_os.config.schema import AutoFixConfig
from autofix_os.db.models import (
    AnalysisRun,
    Plan,
    RepairAttempt,
    Repository,
)
from autofix_os.db.models import (
    Finding as FindingORM,
)
from autofix_os.llm.llm import FakeLLMProvider
from autofix_os.persistence.database import get_session

#: "approved" is a control channel: the provider may never assert it, so a
#: completion that carries it is rejected by the contract.
REJECTED_REASON = "forbidden_approval"

#: The wording the HTTP repair path uses, reused here so both paths name the
#: same event the same way.
EXPECTED_REASON = (
    "Provider output rejected by the provider contract "
    f"({REJECTED_REASON}); the deterministic path was used."
)

VALID_DIAGNOSIS: dict[str, Any] = {
    "finding_id": "F-001",
    "rule_id": "F401",
    "assessment": "valid",
    "confidence": 0.92,
    "explanation": "The imported module is never used.",
    "supporting_evidence": ["scanner evidence"],
    "recommended_action": "proceed_to_plan",
    "root_cause": {
        "summary": "Unused import",
        "failure_mechanism": "F401",
        "affected_components": ["app"],
        "affected_files": ["app.py"],
        "affected_symbols": ["value"],
    },
}

VALID_PLAN: dict[str, Any] = {
    "finding_id": "F-001",
    "strategy": "Remove the unused import.",
    "rationale": "Minimal change that preserves existing behaviour.",
    "proposed_changes": [
        {
            "file_path": "app.py",
            "change_type": "modify",
            "description": "Drop the unused import",
            "estimated_lines_changed": 1,
        }
    ],
    "verification_plan": [
        {"step_name": "scanner_rescan", "check_type": "scanner_rescan", "required": True}
    ],
    "potential_side_effects": [],
    "rollback_criteria": ["Any regression test fails"],
    "estimated_risk": "low",
}


def _git(repo: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True
    )
    return completed.stdout.strip()


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    """A repository with one deterministically fixable file."""
    path = tmp_path / "repo"
    path.mkdir()
    _git(path, "init", "-q")
    _git(path, "config", "user.email", "contract@autofix.test")
    _git(path, "config", "user.name", "Contract")
    # The unused import is what the deterministic ruff fixer repairs.
    (path / "app.py").write_text("import os\n\n\ndef value():\n    return 1\n", encoding="utf-8")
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
    config.sandbox.runtime = "process"
    config.policy.allowed_repair_categories = ["lint", "code_quality"]
    return config


def _seed(db: Session, repo: Path) -> tuple[str, str]:
    """Seed one run and one lint finding; return ``(run_id, finding_id)``."""
    repository = Repository(
        provider="local",
        display_name="contract-fixture",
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
        fingerprint="fp-app-py",
        category="lint",
        rule_id="F401",
        title="Unused import",
        severity="medium",
        confidence="high",
        status="discovered",
        source_scanner="ruff",
        file_path="app.py",
    )
    db.add(finding)
    db.flush()
    db.commit()
    return run.id, finding.id


def _repair(
    db: Session,
    tmp_path: Path,
    run_id: str,
    finding_id: str,
    provider: FakeLLMProvider,
) -> RepairResult:
    service = RepairService(
        config=_config(),
        artifacts_dir=tmp_path / "artifacts",
        worktrees_dir=tmp_path / "worktrees",
        llm_provider=provider,
    )
    # No exception may escape: the contract violation is degraded, not raised.
    return service.execute_repair_for_finding(db, run_id, finding_id)


def _assert_degraded(
    db: Session,
    result: RepairResult,
    *,
    diagnosis_rejected: bool,
) -> RepairAttempt:
    """The shared degradation contract: a named reason, the deterministic path."""
    attempt = db.query(RepairAttempt).first()
    assert attempt is not None, "the attempt must exist"

    # The reason is named, in the wording the HTTP repair path uses.
    diagnosis = json.loads(attempt.diagnosis or "{}")
    plan = json.loads(attempt.plan or "{}")
    if diagnosis_rejected:
        assert diagnosis["assessment"] == "unavailable"
        assert diagnosis["explanation"] == EXPECTED_REASON
    else:
        # The diagnosis was accepted; only the plan broke the contract.
        assert diagnosis["assessment"] == "valid"
    assert plan["strategy"] == "deterministic fixers only"
    assert plan["reason"] == EXPECTED_REASON

    # The deterministic path was used: the deterministic fixer produced the
    # patch, so the rejected model output was never applied.
    assert "-import os" in result.patch_diff
    assert "+import os" not in result.patch_diff

    # The plan row is still written, and it names the reason too.
    plan_row = db.query(Plan).first()
    assert plan_row is not None, "the plan row must still be written"
    assert plan_row.repair_attempt_id == attempt.id
    assert EXPECTED_REASON in (plan_row.tasks or "")

    # The state machine advanced past the plan, and the attempt ended as an
    # explicit outcome rather than a crash.
    assert "plan" in result.state_history
    assert attempt.status in {"verified", "rejected", "unresolved"}
    assert attempt.result_summary
    return attempt


def test_rejected_diagnosis_degrades_to_the_deterministic_path(
    tmp_path: Path, repo: Path
) -> None:
    """A diagnosis that breaks the contract must not abort the repair."""
    provider = FakeLLMProvider(response={**VALID_DIAGNOSIS, "approved": True})

    with get_session(tmp_path / "state.db") as db:
        run_id, finding_id = _seed(db, repo)
        result = _repair(db, tmp_path, run_id, finding_id, provider)

        _assert_degraded(db, result, diagnosis_rejected=True)


def test_rejected_plan_degrades_to_the_deterministic_path(
    tmp_path: Path, repo: Path
) -> None:
    """A plan that breaks the contract must not abort the repair either."""
    provider = FakeLLMProvider(
        responses=[VALID_DIAGNOSIS, {**VALID_PLAN, "approved": True}]
    )

    with get_session(tmp_path / "state.db") as db:
        run_id, finding_id = _seed(db, repo)
        result = _repair(db, tmp_path, run_id, finding_id, provider)

        _assert_degraded(db, result, diagnosis_rejected=False)
