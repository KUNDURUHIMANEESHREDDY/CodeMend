"""Phase 2 report surface: JSON evidence traceability, SARIF 2.1.0, text GAPS.

The reports are generated from the persisted run document, so these tests first
produce a real run through the CLI (with ``FakeScannerAdapter`` injected) and
then assert that every report claim points at an artifact that exists on disk.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

import autofix_os.cli.commands as commands_module
from autofix_os.application.export_service import ExportService
from autofix_os.application.scan_service import ScanService
from autofix_os.cli.main import app as APP
from autofix_os.domain.errors import AutoFixError
from autofix_os.persistence.database import get_session
from autofix_os.scanners.fake_adapter import FakeScannerAdapter

HIGH_FINDING: dict[str, Any] = {
    "rule_id": "B105",
    "category": "security",
    "title": "hardcoded password",
    "description": "a password literal is embedded in source",
    "severity": "high",
    "confidence": "high",
    "file_path": "ok.py",
    "start_line": 2,
    "end_line": 3,
    "remediation": "read the secret from the environment",
}

LOW_FINDING: dict[str, Any] = {
    "rule_id": "E741",
    "category": "lint",
    "title": "ambiguous variable name",
    "description": "single letter l is ambiguous",
    "severity": "low",
    "confidence": "medium",
    "file_path": "ok.py",
    "start_line": 5,
}


@pytest.fixture()
def cli_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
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
    real_service = ScanService

    def factory(config: Any, artifacts_dir: Path, **kwargs: Any) -> ScanService:
        return real_service(config=config, artifacts_dir=artifacts_dir, adapters=adapters)

    monkeypatch.setattr(commands_module, "ScanService", factory)


def _scan(repo: Path, adapters: list[Any], monkeypatch: pytest.MonkeyPatch) -> str:
    _patch_adapters(monkeypatch, adapters)
    result = CliRunner().invoke(APP, ["--json", "scan", str(repo)])
    payload = json.loads(result.stdout)
    run_id = payload["run_id"]
    assert isinstance(run_id, str)
    return run_id


def _report(run_id: str, fmt: str) -> Any:
    result = CliRunner().invoke(APP, ["report", run_id, "--format", fmt])
    assert result.exit_code == 0, result.stdout
    return result.stdout


# ---------------------------------------------------------------------------
# JSON report
# ---------------------------------------------------------------------------
def test_report_json_evidence_matches_a_real_artifact_on_disk(
    cli_env: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, data_dir = cli_env
    run_id = _scan(
        repo,
        [FakeScannerAdapter(name="fake", findings=[dict(HIGH_FINDING)], raw_stdout="RAW-EVIDENCE")],
        monkeypatch,
    )

    payload = json.loads(_report(run_id, "json"))
    assert payload["run_id"] == run_id
    assert payload["matrix_id"]
    assert payload["status"] == "completed"
    assert payload["gaps"] == []
    assert payload["scanners"][0]["scanner_id"] == "fake"
    assert payload["summary"]["findings_total"] == 1

    finding = payload["findings"][0]
    assert finding["rule_family"]
    assert finding["sources_count"] == 1
    evidence = finding["evidence"][0]
    artifact_id = evidence["artifact_id"]
    checksum = evidence["artifact_checksum"]
    assert artifact_id and checksum
    assert evidence["verification"]["verified"] is True
    assert evidence["verification"]["checksum_expected"] == checksum

    db_path = data_dir / "autofix.db"
    connection = sqlite3.connect(str(db_path))
    try:
        row = connection.execute(
            "SELECT checksum_sha256, path FROM artifacts WHERE id = ?", (artifact_id,)
        ).fetchone()
    finally:
        connection.close()
    assert row is not None, "evidence artifact must exist in the database"
    stored_checksum, stored_path = row
    assert stored_checksum == checksum
    artifact_file = Path(stored_path)
    assert artifact_file.exists()
    assert hashlib.sha256(artifact_file.read_bytes()).hexdigest() == checksum

    exported = {item["id"]: item for item in payload["evidence_artifacts"]}
    assert artifact_id in exported
    assert exported[artifact_id]["verified"] is True
    assert exported[artifact_id]["checksum_sha256"] == checksum
    assert exported[artifact_id]["retention_deadline"]


def test_report_json_is_stable_between_runs(
    cli_env: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, _data_dir = cli_env
    run_id = _scan(
        repo,
        [FakeScannerAdapter(name="fake", findings=[dict(HIGH_FINDING), dict(LOW_FINDING)])],
        monkeypatch,
    )
    assert _report(run_id, "json") == _report(run_id, "json")


def test_unknown_report_format_is_invalid_arguments(
    cli_env: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, data_dir = cli_env
    run_id = _scan(repo, [FakeScannerAdapter(name="fake", findings=[])], monkeypatch)

    with get_session(data_dir / "autofix.db") as db:
        service = ExportService(artifacts_dir=data_dir / "artifacts")
        with pytest.raises(AutoFixError) as excinfo:
            service.generate_report(db, run_id, fmt="bogus")
    assert int(excinfo.value.exit_code) == 2


# ---------------------------------------------------------------------------
# SARIF 2.1.0
# ---------------------------------------------------------------------------
def test_report_sarif_is_structurally_valid(
    cli_env: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, _data_dir = cli_env
    run_id = _scan(
        repo,
        [FakeScannerAdapter(name="fake", findings=[dict(HIGH_FINDING), dict(LOW_FINDING)])],
        monkeypatch,
    )

    document = json.loads(_report(run_id, "sarif"))
    assert document["version"] == "2.1.0"
    assert document["$schema"].endswith("sarif-schema-2.1.0.json")
    assert len(document["runs"]) == 1
    run = document["runs"][0]

    rule_ids = [rule["id"] for rule in run["tool"]["driver"]["rules"]]
    assert rule_ids == sorted(set(rule_ids))
    assert set(rule_ids) == {"B105", "E741"}

    levels = {result["ruleId"]: result["level"] for result in run["results"]}
    assert levels["B105"] == "error"
    assert levels["E741"] == "note"
    for result in run["results"]:
        assert result["level"] in {"error", "warning", "note"}
        properties = result["properties"]
        assert properties["fingerprint"]
        assert properties["category"]
        assert properties["sourceScanner"] == "fake"
        assert properties["sourcesCount"] == 1
        assert properties["evidenceArtifactChecksum"]

    invocation = run["invocations"][0]
    assert invocation["executionSuccessful"] is True
    assert invocation["toolExecutionNotifications"] == []


def test_report_sarif_flags_not_installed_scanner(
    cli_env: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, _data_dir = cli_env
    run_id = _scan(repo, [FakeScannerAdapter(name="fake", available=False)], monkeypatch)

    document = json.loads(_report(run_id, "sarif"))
    run = document["runs"][0]
    invocation = run["invocations"][0]
    assert invocation["executionSuccessful"] is False
    notifications = invocation["toolExecutionNotifications"]
    assert notifications
    assert any("fake" in item["message"]["text"] for item in notifications)


# ---------------------------------------------------------------------------
# text report
# ---------------------------------------------------------------------------
def test_text_report_contains_gaps_section(
    cli_env: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, _data_dir = cli_env
    run_id = _scan(
        repo,
        [
            FakeScannerAdapter(name="fake-ok", findings=[dict(HIGH_FINDING)]),
            FakeScannerAdapter(name="fake-missing", available=False),
        ],
        monkeypatch,
    )

    output = _report(run_id, "text")
    assert "GAPS" in output
    assert "fake-missing" in output
    assert "not_installed" in output
    assert "NOTICE" in output
    assert "not a guarantee" in output
    assert "Scanner executions" in output
    # A run with a scanner that did not run is never presented as clean.
    assert "clean" not in output.lower()


def test_text_report_lists_evidence_reference(
    cli_env: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, _data_dir = cli_env
    run_id = _scan(
        repo,
        [FakeScannerAdapter(name="fake", findings=[dict(HIGH_FINDING)], raw_stdout="RAW-EVIDENCE")],
        monkeypatch,
    )

    payload = json.loads(_report(run_id, "json"))
    checksum = payload["findings"][0]["evidence"][0]["artifact_checksum"]
    output = _report(run_id, "text")
    assert "Evidence:" in output
    assert checksum in output
    assert "verified=yes" in output
    assert "sources_count=1" in output


# ---------------------------------------------------------------------------
# service construction
# ---------------------------------------------------------------------------
def test_export_service_can_be_constructed_without_artifacts_dir() -> None:
    service = ExportService()
    assert service.artifacts_dir is None
