"""The scan path must not silently degrade to host execution.

The repair and verification paths are fail-closed: when the configured
container runtime cannot be honoured, they refuse. The scan path was not: it
logged a warning, ran the scanner tools on the host, and the report presented
a host-executed scan as if it had run under the configured isolation. The
operator's declared requirement (``sandbox.required_for_code_execution``) was
never read at all.

These tests pin the repaired contract: the declared requirement is honoured, a
scan that would run on the host is refused unless the operator explicitly
allows it, and either way the result says which runtime executed the tools.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from autofix_os.application import scan_service as scan_service_module
from autofix_os.application.scan_service import ScanService
from autofix_os.config.schema import AutoFixConfig
from autofix_os.db.models import AnalysisRun
from autofix_os.domain.errors import SandboxError
from autofix_os.persistence.database import create_sqlite_engine, ensure_schema
from autofix_os.scanners.broker import ExecutionResult
from autofix_os.scanners.fake_adapter import FakeScannerAdapter

DOCKER_DOWN = "The Docker daemon is not responding."


class _FakeContainerExecutor:
    """A container executor whose tools answer with a clean report.

    The seam wraps an executor in its broker adapter, so the fake speaks the
    executor's contract (``run``), not a broker's.
    """

    runtime = "docker"

    def run(
        self,
        command: list[str],
        cwd: Path,
        timeout: int,
        *,
        writable: bool = False,
        max_output_bytes: int | None = None,
    ) -> ExecutionResult:
        return ExecutionResult(
            exit_code=0,
            stdout="[]",
            stderr="",
            timed_out=False,
            duration_seconds=0.01,
            command=list(command),
        )


def _db(tmp_path: Path) -> Session:
    engine = create_sqlite_engine(tmp_path / "scan.db")
    ensure_schema(engine)
    return Session(engine, expire_on_commit=False)


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "app.py").write_text("import os\n", encoding="utf-8")
    return repo


def _docker_config() -> AutoFixConfig:
    config = AutoFixConfig()
    config.sandbox.runtime = "docker"
    return config


def test_the_scan_is_refused_when_the_container_cannot_be_honoured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The operator asked for isolation: the scan must not run on the host."""
    config = _docker_config()
    config.sandbox.required_for_code_execution = True
    service = ScanService(config, tmp_path / "artifacts")
    monkeypatch.setattr(
        scan_service_module,
        "scanner_executor_for",
        lambda config: (None, DOCKER_DOWN),
    )

    with pytest.raises(SandboxError) as excinfo:
        service.execute_scan(_db(tmp_path), _repo(tmp_path), mode="report")

    message = str(excinfo.value)
    assert "host" in message.lower()
    assert DOCKER_DOWN in message


def test_by_default_a_scan_degrades_visibly_instead_of_refusing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A scan must be possible on a host without Docker -- and it must say so.

    The default is a visible degradation, not a refusal: the result carries the
    runtime that executed the tools and the run's gaps list it. An operator who
    needs isolation sets sandbox.required_for_code_execution and the scan
    refuses (the test above).
    """
    config = _docker_config()
    assert config.sandbox.required_for_code_execution is False
    service = ScanService(config, tmp_path / "artifacts")
    monkeypatch.setattr(
        scan_service_module,
        "scanner_executor_for",
        lambda config: (None, DOCKER_DOWN),
    )

    db = _db(tmp_path)
    try:
        result = service.execute_scan(db, _repo(tmp_path), mode="report")
    finally:
        db.close()

    assert result.scanner_runtime == "host"
    assert result.scanner_runtime_reason
    assert any("host" in gap.lower() for gap in result.gaps)


def test_an_explicitly_allowed_host_fallback_is_recorded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When the operator allows it, the degradation is in the report."""
    config = _docker_config()
    config.sandbox.required_for_code_execution = False
    service = ScanService(config, tmp_path / "artifacts")
    monkeypatch.setattr(
        scan_service_module,
        "scanner_executor_for",
        lambda config: (None, DOCKER_DOWN),
    )

    db = _db(tmp_path)
    try:
        result = service.execute_scan(db, _repo(tmp_path), mode="report")
    finally:
        db.close()

    assert result.scanner_runtime == "host"
    assert result.scanner_runtime_reason
    assert any("host" in gap.lower() for gap in result.gaps)
    assert result.to_dict()["scanner_runtime"] == "host"


def test_a_container_scan_states_its_runtime(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A scan that ran in the container says so, with no degradation."""
    service = ScanService(_docker_config(), tmp_path / "artifacts")
    monkeypatch.setattr(
        scan_service_module,
        "scanner_executor_for",
        lambda config: (_FakeContainerExecutor(), None),
    )

    db = _db(tmp_path)
    try:
        result = service.execute_scan(db, _repo(tmp_path), mode="report")
    finally:
        db.close()

    assert result.scanner_runtime == "container"
    assert not result.scanner_runtime_reason
    assert result.to_dict()["scanner_runtime"] == "container"


def test_the_explicit_process_runtime_is_not_refused(tmp_path: Path) -> None:
    """A1-02: ``sandbox.runtime = "process"`` is the operator's own choice.

    The refusal exists for a *degradation*: the operator asked for a container
    and the container could not be honoured. With ``process`` the operator
    asked for host execution, so there is nothing to refuse -- but the report
    must still not claim the tools ran isolated.
    """
    config = AutoFixConfig()
    config.sandbox.runtime = "process"
    service = ScanService(config, tmp_path / "artifacts", adapters=[FakeScannerAdapter(name="fake-ok")])

    db = _db(tmp_path)
    try:
        result = service.execute_scan(db, _repo(tmp_path), mode="report")
    finally:
        db.close()

    assert result.scanner_runtime != "container"
    assert result.scanner_runtime == "process"
    assert result.to_dict()["scanner_runtime"] == "process"


def test_the_persisted_run_record_names_the_runtime_that_executed_the_tools(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A1-02: the durable run record must not read as an isolated scan.

    ``ScanResult`` carries the runtime, but the *persisted* record is what a
    later reader (``autofix status``, an audit export) sees. A host-executed
    scan stored without that fact reads exactly like an isolated one.
    """
    config = _docker_config()
    config.sandbox.required_for_code_execution = False
    service = ScanService(config, tmp_path / "artifacts", adapters=[FakeScannerAdapter(name="fake-ok")])
    monkeypatch.setattr(
        scan_service_module,
        "scanner_executor_for",
        lambda config: (None, DOCKER_DOWN),
    )

    db = _db(tmp_path)
    try:
        result = service.execute_scan(db, _repo(tmp_path), mode="report")
        run = db.query(AnalysisRun).filter(AnalysisRun.id == result.run_id).first()
    finally:
        db.close()

    assert run is not None
    summary = json.loads(run.scanner_summary or "{}")
    assert summary.get("scanner_runtime") == "host", (
        "the persisted run record does not say which runtime executed the "
        f"scanner tools: {summary}"
    )
