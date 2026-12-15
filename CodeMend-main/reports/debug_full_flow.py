"""Replicate verify_attempt flow and debug patch_apply."""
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

# Monkey-patch _apply_patch to debug
from autofix_os.verification import engine as engine_module

_original_apply_patch = engine_module.VerificationEngine._apply_patch

CR = "\r"

def debug_apply_patch(self, worktree, diff_text):
    print(f"\n=== _apply_patch DEBUG ===")
    print(f"diff_text length: {len(diff_text)}")
    print(f"diff_text has CR: {CR in diff_text}")
    print(f"diff_text first 200 repr: {repr(diff_text[:200])}")
    from autofix_os.repository.git_adapter import normalize_patch_diff
    normalized = normalize_patch_diff(diff_text)
    print(f"normalized has CR: {CR in normalized}")
    print(f"normalized first 200 repr: {repr(normalized[:200])}")
    result = _original_apply_patch(self, worktree, diff_text)
    print(f"_apply_patch result: {result.status} - {result.output[:200] if result.output else ''}")
    return result

engine_module.VerificationEngine._apply_patch = debug_apply_patch

SECRET = "sk-abcdefghijklmnopqrstuvwxyz123456"

def git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)

def make_repo(root, name):
    repo = root / name
    repo.mkdir(parents=True)
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "audit@autofix.test")
    git(repo, "config", "user.name", "Auditor")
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

def build_patch(repo, mutate):
    mutate(repo)
    diff = subprocess.run(
        ["git", "diff", "--no-color"], cwd=repo, capture_output=True, text=True
    ).stdout
    diff = diff.replace("\r\n", "\n").replace("\r", "\n")
    subprocess.run(
        ["git", "checkout", "--", "."], cwd=repo, check=True, capture_output=True, text=True
    )
    return diff

def regression_plus_test_rewrite(repo):
    (repo / "auth.py").write_text("API_KEY = None\n", encoding="utf-8")
    (repo / "calc.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    (repo / "tests" / "test_calc.py").write_text(
        "from calc import add\n\ndef test_add():\n    assert add(2, 3) == -1\n", encoding="utf-8"
    )

with tempfile.TemporaryDirectory(prefix="autofix-debug-") as tmp:
    root = Path(tmp)
    repo = make_repo(root, "debug-repo")
    patch = build_patch(repo, regression_plus_test_rewrite)
    changed = sorted(line[6:].strip() for line in patch.splitlines() if line.startswith("+++ b/"))
    print(f"changed files: {changed}")
    print(f"patch has CR: {CR in patch}")
    print(f"patch first 200: {repr(patch[:200])}")

    with get_session(root / "debug.db") as db:
        config = AutoFixConfig()
        config.scanners.enabled = ["secrets-regex"]
        config.sandbox.runtime = "process"
        scan = ScanService(config, root / "debug-artifacts", adapters=[SecretsAdapter()])
        result = scan.execute_scan(db, repo)
        finding = db.query(FindingORM).filter(FindingORM.analysis_run_id == result.run_id).first()
        run = db.query(AnalysisRun).filter(AnalysisRun.id == result.run_id).first()
        assert finding is not None and run is not None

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

        engine = VerificationEngine(config, root / "debug-worktrees", root / "debug-worktrees")
        outcome = engine.verify_attempt(db, attempt, record=False)
        print(f"\n=== OUTCOME: {outcome.overall} ===")
        for check in outcome.checks:
            print(f"  {check.check_type:<24} {check.status:<14} {check.output[:150]}")
