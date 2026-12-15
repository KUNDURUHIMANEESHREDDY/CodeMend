"""Two gates on the live repair flow that nothing else covers.

Both were open seams reported by the workstreams that owned the neighbouring
code, and both are about the *pre*-verification gates in ``RepairService``:

1. ``--no-model`` (``llm.provider = none``) must run the *deterministic* fixer.
   The flow's diagnosis and plan come from a model; with the null provider the
   old code either asked it for output (and raised) or stopped before the fixer
   ran. It must instead skip model assistance, repair through the deterministic
   fixer, write no plan row, and never fabricate a diagnosis -- and return
   ``unresolved`` with the named fixer reason only when no fixer applies.
2. ``policy.protected_paths`` must be enforced on the flow's diff pre-check, not
   only at the verification gate. The pre-check used a bare ``DiffPolicy()``, so
   an operator's list was ignored on that path.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from autofix_os.application.repair_service import RepairService
from autofix_os.application.scan_service import ScanService
from autofix_os.config.schema import AutoFixConfig
from autofix_os.db.models import Finding as FindingORM
from autofix_os.db.models import Plan, RepairAttempt
from autofix_os.domain.errors import PolicyViolationError
from autofix_os.domain.exit_codes import ExitCode
from autofix_os.orchestration.repair_executor import NO_DETERMINISTIC_FIXER_REASON
from autofix_os.persistence.database import get_session


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True
    )


def _repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "repair@autofix.test")
    _git(root, "config", "user.name", "Repair")
    # F401: exactly the kind of finding the deterministic ruff fixer repairs.
    (root / "app.py").write_text("import os\n\n\ndef value():\n    return 1\n", encoding="utf-8")
    (root / "pyproject.toml").write_text(
        "[project]\nname='gates-fixture'\nversion='0.1.0'\n", encoding="utf-8"
    )
    tests = root / "tests"
    tests.mkdir()
    (tests / "__init__.py").write_text("", encoding="utf-8")
    (tests / "test_app.py").write_text(
        "from app import value\n\ndef test_value():\n    assert value() == 1\n",
        encoding="utf-8",
    )
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "seed")
    return root


def _config() -> AutoFixConfig:
    config = AutoFixConfig()
    config.scanners.enabled = ["ruff"]
    config.sandbox.runtime = "process"
    config.policy.allowed_repair_categories = ["lint", "code_quality"]
    return config


def _first_finding(db: object, repo: Path, config: AutoFixConfig, tmp_path: Path) -> tuple[str, str]:
    """Scan, then return ``(run_id, finding_id)`` for the F401."""
    scan = ScanService(config, tmp_path / "artifacts").execute_scan(db, repo)  # type: ignore[arg-type]
    findings = db.query(FindingORM).all()  # type: ignore[attr-defined]
    assert findings, "the fixture must produce a ruff finding"
    finding = next(f for f in findings if f.file_path == "app.py")
    return scan.run_id, finding.id


def test_no_model_repair_runs_the_deterministic_fixer(tmp_path: Path) -> None:
    """``--no-model``: no provider contacted, no fabricated diagnosis, fixer runs."""
    repo = _repo(tmp_path)
    config = _config()
    # Exactly what ``--no-model`` resolves to (see cli/spec_commands.resolve_config).
    config.llm.provider = "none"
    config.llm.data_sharing_consent = False

    artifacts = tmp_path / "artifacts"
    with get_session(tmp_path / "state.db") as db:
        run_id, finding_id = _first_finding(db, repo, config, tmp_path)

        service = RepairService(config, artifacts, tmp_path / "worktrees")
        result = service.execute_repair_for_finding(db, run_id, finding_id)

        # The deterministic ruff fixer is the only patch source left, and this
        # finding is exactly what it repairs: no model output was needed.
        assert result.status == "verified", result.summary
        assert result.exit_code == ExitCode.SUCCESS
        # The fixer removed the unused import. A removal diff necessarily
        # names the removed line, so the intent is "the import is dropped",
        # not "the string never appears in a diff".
        assert "-import os" in result.patch_diff
        assert "+import os" not in result.patch_diff
        assert any(check["status"] == "passed" for check in result.verification_checks)

        # No plan was produced, so no plan row may claim one was. This is the
        # difference between "we did not model this" and "the model said so".
        assert db.query(Plan).count() == 0

        attempt = db.query(RepairAttempt).first()
        assert attempt is not None
        recorded = json.loads(attempt.diagnosis or "{}")
        assert recorded["assessment"] == "not_run"
        assert json.loads(attempt.plan or "{}")["model_assistance"] == "disabled"


def test_no_model_without_a_fixer_is_a_named_non_repair(tmp_path: Path) -> None:
    """A finding no deterministic fixer covers stops unresolved, with the reason."""
    repo = _repo(tmp_path)
    config = _config()
    config.llm.provider = "none"
    config.llm.data_sharing_consent = False

    artifacts = tmp_path / "artifacts"
    with get_session(tmp_path / "state.db") as db:
        run_id, finding_id = _first_finding(db, repo, config, tmp_path)
        # Point the finding at a file no deterministic fixer covers (.py only).
        finding = db.query(FindingORM).filter(FindingORM.id == finding_id).first()
        assert finding is not None
        finding.file_path = "NOTES.md"
        db.commit()

        service = RepairService(config, artifacts, tmp_path / "worktrees")
        result = service.execute_repair_for_finding(db, run_id, finding_id)

        assert result.status == "unresolved"
        assert result.exit_code == ExitCode.REPAIR_UNVERIFIED_OR_REJECTED
        assert result.summary == NO_DETERMINISTIC_FIXER_REASON
        assert result.patch_diff == ""
        assert db.query(Plan).count() == 0


def test_no_model_does_not_raise_from_the_null_provider(tmp_path: Path) -> None:
    """The null provider is never called: a raise here would fail the whole CLI run."""
    repo = _repo(tmp_path)
    config = _config()
    config.llm.provider = "none"

    with get_session(tmp_path / "state.db") as db:
        run_id, finding_id = _first_finding(db, repo, config, tmp_path)
        service = RepairService(config, tmp_path / "artifacts", tmp_path / "worktrees")
        # ``next(iter(...))`` of an exception is not what we want; assert no raise
        # by simply completing the call.
        service.execute_repair_for_finding(db, run_id, finding_id)


def test_operator_protected_paths_are_enforced_on_the_repair_precheck(tmp_path: Path) -> None:
    """A configured protected path is refused by the pre-check, before verification."""
    repo = _repo(tmp_path)
    config = _config()
    # Operator-only: the repository's own policy cannot widen to here, but the
    # operator can protect a path the core set does not cover.
    config.policy.protected_paths = ["app.py"]

    with get_session(tmp_path / "state.db") as db:
        run_id, finding_id = _first_finding(db, repo, config, tmp_path)
        service = RepairService(config, tmp_path / "artifacts", tmp_path / "worktrees")

        with pytest.raises(PolicyViolationError) as excinfo:
            service.execute_repair_for_finding(db, run_id, finding_id)

        message = str(excinfo.value)
        assert "app.py" in message, message
        assert "protected" in message.lower(), message
