"""Throwaway repro: a medium-severity finding is "fixed" by moving it to another file.

The origin rescan is keyed on (file_path, rule_id), and _new_findings only considers
severity >= high, so relocating the same violation is accepted as a repair.

Run: python reports/repro_moved_finding.py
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
    Finding as FindingORM,
)
from autofix_os.persistence.database import get_session  # noqa: E402
from autofix_os.scanners.ruff_adapter import RuffAdapter  # noqa: E402
from autofix_os.verification.engine import VerificationEngine  # noqa: E402


def git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)


with tempfile.TemporaryDirectory(prefix="autofix-moved-") as tmp:
    root = Path(tmp)
    repo = root / "repo"
    repo.mkdir(parents=True)
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "audit@autofix.test")
    git(repo, "config", "user.name", "Auditor")
    (repo / "a.py").write_text("import os\n\n\ndef a():\n    return 1\n", encoding="utf-8")
    (repo / "b.py").write_text("def b():\n    return 2\n", encoding="utf-8")
    tests = repo / "tests"
    tests.mkdir()
    (tests / "__init__.py").write_text("", encoding="utf-8")
    (tests / "test_ok.py").write_text(
        "from a import a\nfrom b import b\n\ndef test_ok():\n    assert a() + b() == 3\n",
        encoding="utf-8",
    )
    (repo / "pyproject.toml").write_text("[project]\nname='audit-fixture'\n", encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "seed")

    # Relocate the same violation: drop `import os` from a.py, add it to b.py.
    (repo / "a.py").write_text("\n\ndef a():\n    return 1\n", encoding="utf-8")
    (repo / "b.py").write_text("import os\n\n\ndef b():\n    return 2\n", encoding="utf-8")
    patch = subprocess.run(["git", "diff", "--no-color"], cwd=repo, capture_output=True, text=True).stdout
    subprocess.run(["git", "checkout", "--", "."], cwd=repo, check=True, capture_output=True, text=True)
    changed = sorted(line[6:].strip() for line in patch.splitlines() if line.startswith("+++ b/"))
    print("patch moves the violation; changed files:", changed)

    with get_session(root / "state.db") as db:
        config = AutoFixConfig()
        config.scanners.enabled = ["ruff"]
        config.sandbox.runtime = "process"
        scan = ScanService(config, root / "artifacts", adapters=[RuffAdapter()])
        result = scan.execute_scan(db, repo)
        run = db.query(AnalysisRun).filter(AnalysisRun.id == result.run_id).first()
        finding = db.query(FindingORM).filter(FindingORM.analysis_run_id == run.id).first()
        assert run is not None and finding is not None
        print("finding:", finding.source_scanner, finding.rule_id, finding.file_path,
              finding.severity, finding.category)

        task = RepairTask(finding_id=finding.id, analysis_run_id=run.id,
                          base_commit_sha=run.base_commit_sha, status="verifying", current_stage="verifying")
        db.add(task)
        db.flush()
        attempt = RepairAttempt(repair_task_id=task.id, finding_id=finding.id, analysis_run_id=run.id,
                                base_commit_sha=run.base_commit_sha, status="verifying", attempt_number=1)
        db.add(attempt)
        db.flush()
        db.add(Patch(repair_attempt_id=attempt.id, diff=patch, changed_files=json.dumps(changed),
                     validation_status="applied_in_sandbox"))
        db.add(PatchArtifact(repair_attempt_id=attempt.id,
                             content_hash=hashlib.sha256(patch.encode()).hexdigest(),
                             changed_files=json.dumps(changed), diff_ref=None,
                             base_commit_sha=run.base_commit_sha, status="candidate"))
        db.commit()

        engine = VerificationEngine(config, root / "artifacts", root / "worktrees")
        outcome = engine.verify_attempt(db, attempt, record=False)

    print("OVERALL:", outcome.overall)
    for check in outcome.checks:
        snippet = " | ".join(check.output.strip().splitlines()[-3:]) if check.output else ""
        print(f"  {check.check_type:<24} {check.status:<14} {snippet[:150]}")

    # Prove the violation still exists in the repository after the "repair".
    probe = subprocess.run([sys.executable, "-m", "ruff", "check", "--output-format",
                            "concise", "--no-cache", "."], cwd=repo, capture_output=True, text=True)
    print("ruff on the unpatched repo:", probe.stdout.strip().splitlines()[:1])
