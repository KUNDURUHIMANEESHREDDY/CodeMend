"""The scanner sandbox seam is scoped to the operation that opened it.

The previous attempt installed the seam process-wide, so a scan that followed
a repair in the same process ran its scanners through a broker that was no
longer valid for it - and silently lost its checks. The seam is
context-local: it is set on entry, reset on exit (also when the operation
raises), and a later scan sees no seam at all.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from autofix_os.domain.errors import SandboxError
from autofix_os.sandbox.executor import ExecutorScannerBroker, ProcessExecutor
from autofix_os.sandbox.seam import (
    require_scanner_seam,
    sandbox_seam_required,
    scanner_seam,
    scanner_seam_scope,
)
from autofix_os.scanners.broker import ExecutionResult, run_command


class _RecordingExecutor:
    """A container-shaped executor that records what it was asked to run."""

    runtime = "docker"

    def __init__(self, stdout: str = "") -> None:
        self.calls: list[tuple[list[str], Path, int]] = []
        self.stdout = stdout

    def run(
        self, command, cwd, timeout, *, writable: bool = False
    ) -> ExecutionResult:  # noqa: ANN001
        self.calls.append((list(command), Path(cwd), int(timeout)))
        return ExecutionResult(
            exit_code=0,
            stdout=self.stdout,
            stderr="",
            timed_out=False,
            duration_seconds=0.0,
            command=list(command),
        )


def test_the_seam_is_active_inside_the_scope_and_reset_after_it() -> None:
    executor = _RecordingExecutor()

    with scanner_seam_scope(executor) as broker:
        assert broker is not None
        assert scanner_seam() is broker
        assert require_scanner_seam() is broker
        assert sandbox_seam_required() is True

    assert scanner_seam() is None
    assert sandbox_seam_required() is False


def test_the_seam_is_reset_even_when_the_operation_raises() -> None:
    with (
        pytest.raises(RuntimeError, match="boom"),
        scanner_seam_scope(_RecordingExecutor()),
    ):
        raise RuntimeError("boom")

    assert scanner_seam() is None
    assert sandbox_seam_required() is False


def test_the_scanner_argv_reaches_the_executor(tmp_path: Path) -> None:
    executor = _RecordingExecutor()

    with scanner_seam_scope(executor):
        result = run_command(["ruff", "check", "."], cwd=tmp_path, timeout=42)

    assert executor.calls == [(["ruff", "check", "."], tmp_path, 42)]
    assert result.exit_code == 0


def test_a_process_runtime_keeps_the_host_path(tmp_path: Path) -> None:
    """The trusted-local runtime is the host path, and says so."""
    with scanner_seam_scope(ProcessExecutor()) as broker:
        assert broker is None
        assert scanner_seam() is None
        assert sandbox_seam_required() is False
        result = run_command(
            [sys.executable, "-c", "print('host-path')"], cwd=tmp_path, timeout=30
        )

    assert result.exit_code == 0
    assert "host-path" in result.stdout


def test_a_container_runtime_refuses_when_the_seam_is_missing(tmp_path: Path) -> None:
    """A sandbox runtime in force must never fall back to the host silently."""
    with (
        scanner_seam_scope(None, required=True),
        pytest.raises(SandboxError) as excinfo,
    ):
        run_command(["ruff", "--version"], cwd=tmp_path, timeout=30)

    assert excinfo.value.exit_code == 9


def test_the_executor_adapter_satisfies_the_seam_contract() -> None:
    executor = _RecordingExecutor()
    broker = ExecutorScannerBroker(executor)

    broker.run_command(["ruff", "--version"], Path("."), 30)

    assert executor.calls == [(["ruff", "--version"], Path("."), 30)]


def test_a_usable_container_runtime_gives_the_scanners_a_container_executor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A container runtime in force means the scanner tools run in it."""
    from autofix_os.config.schema import AutoFixConfig
    from autofix_os.sandbox import executor as executor_module
    from autofix_os.sandbox.executor import ContainerExecutor, scanner_executor_for
    from autofix_os.sandbox.preflight import ContainerProbe

    monkeypatch.setattr(
        executor_module,
        "probe_container_sandbox",
        lambda config: ContainerProbe(True, "Docker runtime ready."),
    )
    monkeypatch.setattr(executor_module, "_probe_cache", {})

    tool_executor, reason = scanner_executor_for(AutoFixConfig())

    assert isinstance(tool_executor, ContainerExecutor)
    assert reason is None


def test_a_scan_after_a_scoped_operation_still_finds_its_finding(
    tmp_path: Path,
) -> None:
    """The regression that killed the previous attempt.

    A scan that follows a scoped operation in the same process must use the
    host path and still find its finding - a process-wide seam made the scan
    run against a broker that was gone, and it reported nothing.
    """
    from autofix_os.scanners.ruff_adapter import RuffAdapter

    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "app.py").write_text("import os\n", encoding="utf-8")

    adapter = RuffAdapter()
    executor = _RecordingExecutor(stdout="[]")

    with scanner_seam_scope(executor):
        inside = adapter.run(str(repo), timeout=60)

    # Inside the scope the scanner ran through the (fake) container.
    assert executor.calls
    assert inside.findings == []

    # Outside it, the scan is back on the host path and finds its finding.
    assert scanner_seam() is None
    outside = adapter.run(str(repo), timeout=60)

    assert [finding.get("rule_id") or finding.get("code") for finding in outside.findings]
