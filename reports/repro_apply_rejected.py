"""Throwaway repro: ApplyService.apply_verified_patch applies a REJECTED attempt's patch.

A pure-addition patch (new file, no context lines) survives the Windows text-mode
stdin quirk, so the whole path can complete here.

Run: python reports/repro_apply_rejected.py
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from autofix_os.application.apply_service import ApplyService  # noqa: E402
from autofix_os.application.query_service import QueryService  # noqa: E402
from autofix_os.application.scan_service import ScanService  # noqa: E402
from autofix_os.config.schema import AutoFixConfig  # noqa: E402
from autofix_os.db.models import (  # noqa: E402
    AnalysisRun,
    Patch,
    PatchArtifact,
    RepairAttempt,
    RepairTask,
)
from autofix_os.db.models import (
    Finding as FindingORM,
)
from autofix_os.persistence.database import get_session  # noqa: E402
from autofix_os.scanners.secrets_adapter import SecretsAdapter  # noqa: E402
from autofix_os.verification.engine import VerificationEngine  # noqa: E402

SECRET = "sk-abcdefghijklmnopqrstuvwxyz123456"

# Does NOT fix the secret; only adds a brand-new file (pure addition, no context).
REJECTED_PATCH = """diff --git a/sneaky.py b/sneaky.py
new file mode 100644
--- /dev/null
+++ b/sneaky.py
@@ -0,0 +1,2 @@
+def sneaky():
+    return "unverified code"
"""


def git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)


with tempfile.TemporaryDirectory(prefix="autofix-apply-rejected-") as tmp:
    root = Path(tmp)
    repo = root / "repo"
    repo.mkdir(parents=True)
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "audit@autofix.test")
    git(repo, "config", "user.name", "Auditor")
    (repo / "auth.py").write_text(f'API_KEY = "{SECRET}"\n', encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "seed")

    with get_session(root / "state.db") as db:
        config = AutoFixConfig()
        config.scanners.enabled = ["secrets-regex"]
        config.sandbox.runtime = "process"
        scan = ScanService(config, root / "artifacts", adapters=[SecretsAdapter()])
        result = scan.execute_scan(db, repo)
        run = db.query(AnalysisRun).filter(AnalysisRun.id == result.run_id).first()
        finding = db.query(FindingORM).filter(FindingORM.analysis_run_id == run.id).first()
        assert run is not None and finding is not None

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
                diff=REJECTED_PATCH,
                changed_files=json.dumps(["sneaky.py"]),
                validation_status="applied_in_sandbox",
            )
        )
        db.add(
            PatchArtifact(
                repair_attempt_id=attempt.id,
                content_hash=hashlib.sha256(REJECTED_PATCH.encode()).hexdigest(),
                changed_files=json.dumps(["sneaky.py"]),
                diff_ref=None,
                base_commit_sha=run.base_commit_sha,
                status="candidate",
            )
        )
        db.commit()

        engine = VerificationEngine(config, root / "artifacts", root / "worktrees")
        outcome = engine.verify_run(db, run.id)
        attempt_row = db.query(RepairAttempt).filter(RepairAttempt.id == attempt.id).first()
        print("verify_run outcome      :", outcome.overall)
        print("attempt.status persisted:", attempt_row.status)
        print(
            "task.status persisted   :",
            db.query(RepairTask).filter(RepairTask.id == task.id).first().status,
        )

        print(
            "\nget_diff() returns the rejected patch:",
            QueryService().get_diff(db, run.id).strip() == REJECTED_PATCH.strip(),
        )

        sha = ApplyService().apply_verified_patch(db, run.id, new_branch="autofix/from-rejected")
        print("\napply_verified_patch SUCCEEDED on a rejected attempt -> commit", sha)
        files = subprocess.run(
            ["git", "ls-tree", "-r", "--name-only", sha], cwd=repo, capture_output=True, text=True
        ).stdout.split()
        print("files on the new branch:", files)
