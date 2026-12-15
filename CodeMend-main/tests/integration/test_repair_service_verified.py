"""End-to-end proof for the terminal repair path.

A real Ruff finding is repaired by ``RepairService`` inside a disposable
worktree and the result is decided by ``VerificationEngine``, not by the patch
producer. The active worktree is compared before/after.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from autofix_os.application.repair_service import RepairService
from autofix_os.application.scan_service import ScanService
from autofix_os.config.schema import AutoFixConfig
from autofix_os.db.models import Finding as FindingORM
from autofix_os.persistence.database import get_session
from autofix_os.verification.engine import VerificationEngine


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
    _git(root, "config", "core.autocrlf", "false")
    (root / "app.py").write_text("import os\n\n\ndef value():\n    return 1\n", encoding="utf-8", newline="\n")
    (root / "pyproject.toml").write_text(
        "[project]\nname='repair-fixture'\nversion='0.1.0'\n", encoding="utf-8", newline="\n"
    )
    tests = root / "tests"
    tests.mkdir()
    (tests / "__init__.py").write_text("", encoding="utf-8", newline="\n")
    (tests / "test_app.py").write_text(
        "from app import value\n\ndef test_value():\n    assert value() == 1\n",
        encoding="utf-8", newline="\n",
    )
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "seed")
    return root


def test_ruff_finding_is_repaired_and_independently_verified(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    config = AutoFixConfig()
    config.scanners.enabled = ["ruff"]
    config.sandbox.runtime = "process"
    config.policy.allowed_repair_categories = ["lint", "code_quality"]
    artifacts = tmp_path / "artifacts"
    worktrees = tmp_path / "worktrees"

    with get_session(tmp_path / "state.db") as db:
        scan = ScanService(config, artifacts).execute_scan(db, repo)
        finding = (
            db.query(FindingORM)
            .filter(FindingORM.analysis_run_id == scan.run_id)
            .first()
        )
        assert finding is not None
        assert finding.rule_id == "F401"

        before = _git(repo, "status", "--porcelain").stdout
        before_head = _git(repo, "rev-parse", "HEAD").stdout.strip()

        service = RepairService(config, artifacts, worktrees)
        result = service.execute_repair_for_finding(
            db, run_id=scan.run_id, finding_id=finding.id
        )
        assert result.status == "verified", result.summary
        assert result.exit_code.value == 0
        assert any(check["status"] == "passed" for check in result.verification_checks)

        # Re-run the gate from persisted state alone. It must reach the same
        # verdict by rebuilding the base commit in another fresh worktree.
        outcome = VerificationEngine(config, artifacts, worktrees).verify_run(
            db, scan.run_id
        )
        assert outcome.overall == "verified", outcome.to_dict()

    assert _git(repo, "status", "--porcelain").stdout == before
    assert _git(repo, "rev-parse", "HEAD").stdout.strip() == before_head
    assert "import os" in (repo / "app.py").read_text(encoding="utf-8")
    assert not any(worktrees.iterdir())
