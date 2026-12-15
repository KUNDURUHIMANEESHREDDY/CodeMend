"""CLI wiring for the independent verification gate."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from autofix_os.application.scan_service import ScanService
from autofix_os.cli.main import app as APP
from autofix_os.config.schema import AutoFixConfig
from autofix_os.db.models import (
    AnalysisRun,
    Patch,
    PatchArtifact,
    RepairAttempt,
    RepairTask,
)
from autofix_os.db.models import Finding as FindingORM
from autofix_os.persistence.database import get_session
from autofix_os.scanners.secrets_adapter import SecretsAdapter

SECRET = "sk-abcdefghijklmnopqrstuvwxyz123456"
PATCH = f"""--- a/auth.py
+++ b/auth.py
@@ -1 +1 @@
-API_KEY = "{SECRET}"
+API_KEY = None
"""


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)


@pytest.fixture()
def verified_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[str, Path]:
    data = tmp_path / "data"
    config = tmp_path / "config"
    repo = tmp_path / "repo"
    for path in (data, config, repo):
        path.mkdir()
    (config / "config.toml").write_text(
        '[scanners]\nenabled = ["secrets-regex"]\n\n[sandbox]\nruntime = "process"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("AUTOFIX_DATA_DIR", str(data))
    monkeypatch.setenv("AUTOFIX_CONFIG_DIR", str(config))

    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "cli@autofix.test")
    _git(repo, "config", "user.name", "CLI")
    _git(repo, "config", "core.autocrlf", "false")
    (repo / "auth.py").write_text(f'API_KEY = "{SECRET}"\n', encoding="utf-8", newline="\n")
    tests = repo / "tests"
    tests.mkdir()
    (tests / "test_auth.py").write_text(
        "def test_truth():\n    assert True\n", encoding="utf-8", newline="\n"
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "seed")

    db_path = data / "autofix.db"
    with get_session(db_path) as db:
        cfg = AutoFixConfig()
        cfg.scanners.enabled = ["secrets-regex"]
        cfg.sandbox.runtime = "process"
        scan = ScanService(cfg, data / "artifacts", adapters=[SecretsAdapter()]).execute_scan(
            db, repo
        )
        finding = db.query(FindingORM).filter(FindingORM.analysis_run_id == scan.run_id).first()
        assert finding is not None
        run = db.query(AnalysisRun).filter(AnalysisRun.id == scan.run_id).first()
        assert run is not None
        task = RepairTask(
            finding_id=finding.id,
            analysis_run_id=run.id,
            base_commit_sha=run.base_commit_sha,
            status="verifying",
        )
        db.add(task)
        db.flush()
        attempt = RepairAttempt(
            repair_task_id=task.id,
            finding_id=finding.id,
            analysis_run_id=run.id,
            base_commit_sha=run.base_commit_sha,
            status="verifying",
        )
        db.add(attempt)
        db.flush()
        db.add(
            Patch(
                repair_attempt_id=attempt.id,
                diff=PATCH,
                changed_files=json.dumps(["auth.py"]),
                validation_status="applied_in_sandbox",
            )
        )
        db.add(
            PatchArtifact(
                repair_attempt_id=attempt.id,
                content_hash=hashlib.sha256(PATCH.encode()).hexdigest(),
                changed_files=json.dumps(["auth.py"]),
                base_commit_sha=run.base_commit_sha,
                status="candidate",
            )
        )
        db.commit()
    return scan.run_id, data


def test_cli_verify_json_and_exit_zero(verified_run: tuple[str, Path]) -> None:
    run_id, _data = verified_run
    result = CliRunner().invoke(APP, ["--json", "verify", run_id])
    assert result.exit_code == 0, result.stdout
    payload = json.loads(result.stdout)
    assert payload["status"] == "verified"
    assert payload["exit_code"] == 0
    assert payload["attempts"][0]["overall"] == "verified"


def test_cli_verify_missing_run_exits_five(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTOFIX_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("AUTOFIX_CONFIG_DIR", str(tmp_path / "config"))
    result = CliRunner().invoke(APP, ["--json", "verify", "missing-run"])
    assert result.exit_code != 0
    assert "not found" in result.stdout.lower() or "not found" in result.exception.__str__().lower()
