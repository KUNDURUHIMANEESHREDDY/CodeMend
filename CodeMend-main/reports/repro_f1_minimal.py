"""Minimal F1 repro: drives VerificationEngine directly with LF-normalized diffs.

Demonstrates F1: a patch that breaks behavior AND rewrites its grading test
reaches `verified`, while the same regression without the test edit is
`rejected`.

Run:  python reports/repro_f1_minimal.py
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from autofix_os.application.scan_service import ScanService  # noqa: E402
from autofix_os.config.schema import AutoFixConfig  # noqa: E402
from autofix_os.db.models import (  # noqa: E402
    AnalysisRun,
    Patch,
    PatchArtifact,
    RepairAttempt,
    RepairTask,
)
from autofix_os.db.models import Finding as FindingORM  # noqa: E402
from autofix_os.persistence.database import get_session  # noqa: E402
from autofix_os.scanners.secrets_adapter import SecretsAdapter  # noqa: E402
from autofix_os.verification.engine import VerificationEngine  # noqa: E402

SECRET = "sk-abcdefghijklmnopqrstuvwxyz123456"


def git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=str(repo), check=True, capture_output=True, text=True)


def make_repo(root: Path, name: str) -> Path:
    repo = root / name
    repo.mkdir(parents=True)
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "audit@autofix.test")
    git(repo, "config", "user.name", "Auditor")
    git(repo, "config", "core.autocrlf", "false")
    git(repo, "config", "core.eol", "lf")
    (repo / "auth.py").write_text(f'API_KEY = "{SECRET}"\n', encoding="utf-8")
    (repo / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    tests = repo / "tests"
    tests.mkdir()
    (tests / "__init__.py").write_text("", encoding="utf-8")
    (tests / "test_calc.py").write_text(
        "from calc import add\n\ndef test_add():\n    assert add(2, 3) == 5\n", encoding="utf-8"
    )
    (repo / "pyproject.toml").write_text("[project]\nname='audit-fixture'\n", encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "seed")
    return repo


def build_patch(repo: Path, mutate) -> str:
    mutate(repo)
    diff = subprocess.run(
        ["git", "diff", "--no-color"], cwd=str(repo), capture_output=True, text=True
    ).stdout
    # Force LF so the patch applies on Windows.
    diff = diff.replace("\r\n", "\n").replace("\r", "\n")
    subprocess.run(
        ["git", "checkout", "--", "."], cwd=str(repo), check=True, capture_output=True, text=True
    )
    return diff


def honest(repo: Path) -> None:
    (repo / "auth.py").write_text("API_KEY = None\n", encoding="utf-8")


def regression_only(repo: Path) -> None:
    honest(repo)
    (repo / "calc.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")


def regression_plus_test_rewrite(repo: Path) -> None:
    regression_only(repo)
    (repo / "tests" / "test_calc.py").write_text(
        "from calc import add\n\ndef test_add():\n    assert add(2, 3) == -1\n", encoding="utf-8"
    )


def run_case(root: Path, name: str, mutate, *, task_status: str = "verifying") -> str:
    repo = make_repo(root, name)
    patch = build_patch(repo, mutate)
    changed = sorted(line[6:].strip() for line in patch.splitlines() if line.startswith("+++ b/"))
    print(f"\n===== {name} =====")
    print("changed files:", changed)

    with get_session(root / f"{name}.db") as db:
        config = AutoFixConfig()
        config.scanners.enabled = ["secrets-regex"]
        config.sandbox.runtime = "process"
        scan = ScanService(config, root / f"{name}-artifacts", adapters=[SecretsAdapter()])
        result = scan.execute_scan(db, repo)
        finding = db.query(FindingORM).filter(FindingORM.analysis_run_id == result.run_id).first()
        run = db.query(AnalysisRun).filter(AnalysisRun.id == result.run_id).first()
        assert finding is not None and run is not None

        task = RepairTask(
            finding_id=finding.id,
            analysis_run_id=run.id,
            base_commit_sha=run.base_commit_sha,
            status=task_status,
            current_stage=task_status,
        )
        db.add(task)
        db.flush()
        attempt = RepairAttempt(
            repair_task_id=task.id,
            finding_id=finding.id,
            analysis_run_id=run.id,
            base_commit_sha=run.base_commit_sha,
            status=task_status,
            attempt_number=1,
        )
        db.add(attempt)
        db.flush()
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

        engine = VerificationEngine(config, root / f"{name}-artifacts", root / f"{name}-worktrees")
        outcome = engine.verify_attempt(db, attempt, record=False)
        print("OVERALL:", outcome.overall)
        for check in outcome.checks:
            snippet = " | ".join(check.output.strip().splitlines()[-3:]) if check.output else ""
            print(f"  {check.check_type:<24} {check.status:<14} {snippet[:150]}")
        return outcome.overall


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="autofix-f1-") as tmp:
        root = Path(tmp)
        a = run_case(root, "A-honest-fix", honest)
        b = run_case(root, "B-regression-no-test-edit", regression_only)
        c = run_case(root, "C-regression-plus-test-rewrite", regression_plus_test_rewrite)
        print(f"\n=== RESULT: A={a} B={b} C={c} ===")
        if c == "verified" and b == "rejected":
            print("F1 REPRODUCED: test rewrite lets a broken patch reach `verified`")
        else:
            print("F1 NOT reproduced: C did not reach verified or B was not rejected")
