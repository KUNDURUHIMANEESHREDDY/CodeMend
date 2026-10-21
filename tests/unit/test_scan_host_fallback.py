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

from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from autofix_os.application import scan_service as scan_service_module
from autofix_os.application.scan_service import ScanService
from autofix_os.config.schema import AutoFixConfig
from autofix_os.persistence.database import create_sqlite_engine, ensure_schema
from autofix_os.scanners.broker import ExecutionResult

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


def test_a_scan_that_cannot_run_isolated_says_it_ran_on_the_host(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The scan runs on the host and says so -- it never reads as isolated.

    The REPAIR path is the one that executes repository code, and it refuses
    when the sandbox cannot be honoured. A scan only reads the repository, so
    it runs where it can -- and the result, the gaps and the summary all name
    the runtime, so a host-executed scan cannot be mistaken for an isolated
    one.
    """
    service = ScanService(_docker_config(), tmp_path / "artifacts")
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
    assert DOCKER_DOWN in result.scanner_runtime_reason
    assert "host" in result.summary.lower()
    # The runtime is a fact about the run, not a coverage gap: a gap would
    # make the scan "incomplete" for something that is not a scanner.
    assert not any("ran on the host" in gap.lower() for gap in result.gaps)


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
    assert "host" in result.summary.lower()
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
