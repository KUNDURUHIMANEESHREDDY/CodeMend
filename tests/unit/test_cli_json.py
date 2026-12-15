"""Phase 2 CLI JSON surface: ``scan --json``, the exit-code matrix, ``init``.

These tests drive the real Typer app through ``click``'s ``CliRunner`` with a
throwaway data/config directory, using the ``FakeScannerAdapter`` injection seam
so no real scanner or network access is needed.
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

import autofix_os
import autofix_os.cli.commands as commands_module
from autofix_os.application.scan_service import ScanService
from autofix_os.cli.main import app as APP
from autofix_os.domain.errors import SandboxError
from autofix_os.scanners.fake_adapter import FakeScannerAdapter

REQUIRED_SCAN_KEYS = {
    "status",
    "run_id",
    "repository_id",
    "matrix_id",
    "base_commit_sha",
    "is_dirty",
    "languages",
    "summary",
    "scanners",
    "gaps",
    "findings",
    "errors",
    "exit_code",
    "summary_text",
}

HIGH_FINDING: dict[str, Any] = {
    "rule_id": "X001",
    "category": "security",
    "title": "hardcoded credential",
    "description": "a credential is hardcoded",
    "severity": "high",
    "confidence": "high",
    "file_path": "ok.py",
    "start_line": 1,
    "end_line": 1,
    "remediation": "read the value from the environment",
}


@pytest.fixture()
def cli_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    """Throwaway data/config dirs plus a tiny Python repo."""
    data_dir = tmp_path / "data"
    config_dir = tmp_path / "config"
    repo = tmp_path / "repo"
    for directory in (data_dir, config_dir, repo):
        directory.mkdir()
    (repo / "ok.py").write_text('print("hello")\n', encoding="utf-8")
    (config_dir / "config.toml").write_text(
        '[policy]\nfailure_severity_threshold = "low"\n', encoding="utf-8"
    )
    monkeypatch.setenv("AUTOFIX_DATA_DIR", str(data_dir))
    monkeypatch.setenv("AUTOFIX_CONFIG_DIR", str(config_dir))
    return repo, data_dir


def _patch_adapters(monkeypatch: pytest.MonkeyPatch, adapters: list[Any]) -> None:
    """Inject an explicit adapter list into the CLI-constructed ScanService."""
    real_service = ScanService

    def factory(config: Any, artifacts_dir: Path, **kwargs: Any) -> ScanService:
        return real_service(config=config, artifacts_dir=artifacts_dir, adapters=adapters)

    monkeypatch.setattr(commands_module, "ScanService", factory)


def _scan_json(repo: Path) -> dict[str, Any]:
    result = CliRunner().invoke(APP, ["--json", "scan", str(repo)])
    payload = json.loads(result.stdout)
    assert isinstance(payload, dict)
    return payload


# ---------------------------------------------------------------------------
# (a) scan --json document shape
# ---------------------------------------------------------------------------
def test_scan_json_is_structured_document_with_evidence(
    cli_env: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, _data_dir = cli_env
    _patch_adapters(
        monkeypatch,
        [FakeScannerAdapter(name="fake", findings=[dict(HIGH_FINDING)], raw_stdout="RAW-EVIDENCE")],
    )

    result = CliRunner().invoke(APP, ["--json", "scan", str(repo)])
    assert result.exit_code == 3, result.stdout
    payload = json.loads(result.stdout)

    assert set(payload) >= REQUIRED_SCAN_KEYS
    # ``summary`` is a structured dict, not the old human string.
    assert isinstance(payload["summary"], dict)
    assert payload["summary"]["findings_total"] == 1
    assert payload["summary"]["scanners_run"] == ["fake"]
    assert payload["summary_text"] and isinstance(payload["summary_text"], str)
    assert payload["exit_code"] == 3
    assert payload["matrix_id"]
    assert payload["status"] == "completed"
    finding = payload["findings"][0]
    assert finding["rule_family"]
    assert finding["sources_count"] == 1
    assert finding["evidence"], "finding must carry its stored evidence reference"
    assert finding["evidence"][0]["artifact_id"]
    assert finding["evidence"][0]["artifact_checksum"]


def test_scan_human_output_shows_matrix_scanners_and_gaps(
    cli_env: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, _data_dir = cli_env
    _patch_adapters(
        monkeypatch,
        [
            FakeScannerAdapter(name="fake-ok", findings=[]),
            FakeScannerAdapter(name="fake-missing", available=False),
        ],
    )

    result = CliRunner().invoke(APP, ["scan", str(repo)])
    assert result.exit_code == 4, result.stdout
    output = result.stdout
    assert "phase2.python.v1" in output
    assert "Matrix:" in output
    assert "GAPS" in output
    assert "fake-missing" in output
    assert "not_installed" in output
    # The c-word is only ever claimed when the run is genuinely clean.
    assert "clean" not in output.lower()


def test_scan_human_output_claims_clean_only_when_clean(
    cli_env: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, _data_dir = cli_env
    _patch_adapters(monkeypatch, [FakeScannerAdapter(name="fake-ok", findings=[])])

    result = CliRunner().invoke(APP, ["scan", str(repo)])
    assert result.exit_code == 0, result.stdout
    assert "Result: clean" in result.stdout
    assert "GAPS" not in result.stdout


# ---------------------------------------------------------------------------
# (b) distinct exit codes
# ---------------------------------------------------------------------------
def test_exit_code_zero_when_every_scanner_completed_clean(
    cli_env: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, _data_dir = cli_env
    _patch_adapters(monkeypatch, [FakeScannerAdapter(name="fake", findings=[])])
    payload = _scan_json(repo)
    assert payload["exit_code"] == 0
    assert payload["summary"]["clean"] is True
    assert payload["gaps"] == []


def test_exit_code_three_when_findings_reach_threshold(
    cli_env: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, _data_dir = cli_env
    _patch_adapters(monkeypatch, [FakeScannerAdapter(name="fake", findings=[dict(HIGH_FINDING)])])
    payload = _scan_json(repo)
    assert payload["exit_code"] == 3
    assert payload["summary"]["clean"] is False


def test_exit_code_four_when_required_scanner_unavailable(
    cli_env: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, _data_dir = cli_env
    _patch_adapters(monkeypatch, [FakeScannerAdapter(name="fake", available=False)])
    payload = _scan_json(repo)
    assert payload["exit_code"] == 4
    assert payload["status"] == "incomplete"
    assert payload["gaps"]


def test_exit_code_two_for_unknown_scanner_id(cli_env: tuple[Path, Path]) -> None:
    repo, _data_dir = cli_env
    config_dir = Path(os.environ["AUTOFIX_CONFIG_DIR"])
    (config_dir / "config.toml").write_text(
        '[scanners]\nenabled = ["definitely-not-a-registered-scanner"]\n', encoding="utf-8"
    )

    src_dir = Path(autofix_os.__file__).resolve().parents[1]
    run_env = dict(os.environ)
    run_env["PYTHONPATH"] = os.pathsep.join(
        [str(src_dir), run_env.get("PYTHONPATH", "")]
    ).rstrip(os.pathsep)

    proc = subprocess.run(
        [sys.executable, "-m", "autofix_os.cli.main", "--json", "scan", str(repo)],
        capture_output=True,
        text=True,
        timeout=300,
        env=run_env,
        check=False,
    )
    assert proc.returncode == 2, (proc.returncode, proc.stdout, proc.stderr)
    payload = json.loads(proc.stdout)
    assert payload["exit_code"] == 2
    assert "definitely-not-a-registered-scanner" in payload["error"]


# ---------------------------------------------------------------------------
# findings --json: full provenance fields
# ---------------------------------------------------------------------------
def test_findings_json_includes_provenance_and_evidence(
    cli_env: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, _data_dir = cli_env
    _patch_adapters(monkeypatch, [FakeScannerAdapter(name="fake", findings=[dict(HIGH_FINDING)])])
    run_id = _scan_json(repo)["run_id"]

    result = CliRunner().invoke(APP, ["--json", "findings", run_id, "--sort", "rule"])
    assert result.exit_code == 0, result.stdout
    documents = json.loads(result.stdout)
    assert len(documents) == 1
    document = documents[0]
    for key in (
        "id",
        "fingerprint",
        "rule_family",
        "category",
        "rule_id",
        "severity",
        "end_line",
        "sources_count",
        "remediation",
        "evidence",
    ):
        assert key in document, key
    assert document["end_line"] == 1
    assert document["evidence"][0]["artifact_id"]
    assert document["evidence"][0]["verification"]["verified"] is True


def test_findings_filters_and_limit(
    cli_env: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, _data_dir = cli_env
    second = dict(HIGH_FINDING, rule_id="X002", category="lint", severity="low", title="style nit")
    _patch_adapters(
        monkeypatch, [FakeScannerAdapter(name="fake", findings=[dict(HIGH_FINDING), second])]
    )
    run_id = _scan_json(repo)["run_id"]

    runner = CliRunner()
    only_security = runner.invoke(
        APP, ["--json", "findings", run_id, "--category", "security", "--sort", "rule"]
    )
    security_docs = json.loads(only_security.stdout)
    assert [doc["rule_id"] for doc in security_docs] == ["X001"]

    limited = runner.invoke(APP, ["--json", "findings", run_id, "--limit", "1", "--sort", "severity"])
    assert len(json.loads(limited.stdout)) == 1
    # severity sort puts the high finding first
    assert json.loads(limited.stdout)[0]["severity"] == "high"


# ---------------------------------------------------------------------------
# init: idempotent schema creation through persistence.database.init_db
# ---------------------------------------------------------------------------
def test_findings_evidence_flag_renders_verification(
    cli_env: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, _data_dir = cli_env
    _patch_adapters(
        monkeypatch,
        [FakeScannerAdapter(name="fake", findings=[dict(HIGH_FINDING)], raw_stdout="RAW-EVIDENCE")],
    )
    run_id = _scan_json(repo)["run_id"]

    result = CliRunner().invoke(APP, ["findings", run_id, "--evidence"])
    assert result.exit_code == 0, result.stdout
    output = result.stdout
    assert "Evidence for finding" in output
    assert "verified=yes" in output
    assert "checksum=" in output
    assert "excerpt:" in output


def test_init_is_idempotent_and_creates_schema(cli_env: tuple[Path, Path]) -> None:
    _repo, _data_dir = cli_env
    runner = CliRunner()
    first = runner.invoke(APP, ["--json", "init"])
    assert first.exit_code == 0, first.stdout
    payload = json.loads(first.stdout)
    db_path = Path(payload["db_path"])
    assert db_path.exists()

    second = runner.invoke(APP, ["--json", "init"])
    assert second.exit_code == 0, second.stdout
    assert json.loads(second.stdout)["db_path"] == str(db_path)

    connection = sqlite3.connect(str(db_path))
    try:
        tables = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
    finally:
        connection.close()
    assert {"analysis_runs", "findings", "finding_evidence", "artifacts"} <= tables


def test_a_domain_error_in_json_mode_is_a_document_with_its_domain_exit_code(
    cli_env: tuple[Path, Path],
) -> None:
    """A domain error is a result, not an exception.

    The command is invoked directly through Typer, so nothing but the command
    itself can turn the error into a result. Before, the error escaped as an
    exception: stdout was empty and the exit code was a generic 1.
    """
    _repo, _data_dir = cli_env

    result = CliRunner().invoke(APP, ["--json", "verify", "missing-run"])

    assert result.exit_code == 5, result.stdout
    payload = json.loads(result.stdout)
    assert payload["status"] == "error"
    assert payload["exit_code"] == 5
    assert "not found" in payload["error"].lower()


def test_a_domain_error_in_human_mode_prints_the_message_and_keeps_the_code(
    cli_env: tuple[Path, Path],
) -> None:
    """The human-readable mode says what happened and exits with the same code."""
    _repo, _data_dir = cli_env

    result = CliRunner().invoke(APP, ["verify", "missing-run"])

    assert result.exit_code == 5, result.stdout
    assert "not found" in " ".join((result.stdout + result.stderr).split()).lower()


def test_the_repair_command_reports_a_refusal_as_a_json_document(
    cli_env: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The repair path refuses too, and it says so in the same shape."""

    class _RefusingRepairService:
        def __init__(self, **kwargs: Any) -> None:
            self.kwargs = kwargs

        def execute_repair_for_finding(self, db: Any, *, run_id: str, finding_id: str) -> Any:
            raise SandboxError("Scan refused: the container runtime is not usable")

    monkeypatch.setattr(commands_module, "RepairService", _RefusingRepairService)

    result = CliRunner().invoke(APP, ["--json", "repair", "run-1", "--finding", "finding-1"])

    assert result.exit_code == 9, result.stdout
    payload = json.loads(result.stdout)
    assert payload["status"] == "error"
    assert payload["exit_code"] == 9
    assert "not usable" in payload["error"]
