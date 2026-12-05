"""The configured output cap must reach the container, and truncation must be told apart.

The operator's ``scanners.max_output_bytes`` has to apply on the container
path exactly as it does on the host path. When it does not, the container
broker cuts a scanner report at its own smaller default and the adapter
reports "malformed output" - a wrong diagnosis of a tool that did not fail.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from autofix_os.sandbox import container_broker as broker_module
from autofix_os.sandbox.executor import ExecutorScannerBroker
from autofix_os.sandbox.seam import scanner_seam_scope
from autofix_os.scanners.broker import ExecutionResult, run_command


class _RecordingExecutor:
    """A container-shaped executor that records what it was asked to run."""

    runtime = "docker"

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def run(
        self,
        command,
        cwd,
        timeout,
        *,
        writable: bool = False,
        max_output_bytes: int | None = None,
    ) -> ExecutionResult:  # noqa: ANN001
        self.calls.append(
            {
                "command": list(command),
                "cwd": Path(cwd),
                "timeout": int(timeout),
                "max_output_bytes": max_output_bytes,
            }
        )
        return ExecutionResult(
            exit_code=0,
            stdout="",
            stderr="",
            timed_out=False,
            duration_seconds=0.0,
            command=list(command),
        )

    def python_command(self, *args: str) -> list[str]:
        return ["python", *args]


def test_the_configured_cap_reaches_the_executor(tmp_path: Path) -> None:
    """The cap the caller passes must win over the broker's default."""
    executor = _RecordingExecutor()

    with scanner_seam_scope(executor):
        run_command(
            ["ruff", "check", "."],
            cwd=tmp_path,
            timeout=30,
            max_output_bytes=10_000_000,
        )

    assert executor.calls, "the scanner command must reach the executor"
    assert executor.calls[0]["max_output_bytes"] == 10_000_000


def test_the_seam_broker_forwards_the_cap_to_the_executor(tmp_path: Path) -> None:
    executor = _RecordingExecutor()
    broker = ExecutorScannerBroker(executor)

    broker.run_command(["ruff", "--version"], tmp_path, 30, max_output_bytes=1234)

    assert executor.calls[0]["max_output_bytes"] == 1234


def test_the_container_broker_cuts_at_the_cap_it_is_given(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The cap the caller passes must win over the broker's own default."""

    class _FakeProc:
        returncode = 0

    def _fake_run(_cmd, **kwargs):  # noqa: ANN001, ANN202
        # A real child writes into the redirected handles; the broker reads
        # only a bounded head of those files.
        kwargs["stdout"].write(b"x" * 5000)
        return _FakeProc()

    monkeypatch.setattr(broker_module.subprocess, "run", _fake_run)
    broker = broker_module.ContainerSandboxBroker(image="autofix-sandbox:test")

    result = broker.run_command(
        ["docker", "build"], cwd=tmp_path, timeout=30, max_output_bytes=100
    )

    assert len(result.stdout) <= 100 + len("\n[TRUNCATED]")
    assert "[TRUNCATED]" in result.stdout
    # The container path must carry the same truncation signal the host path
    # carries, so an adapter can tell a truncated report from a malformed one.
    assert result.truncated is True


def test_a_truncated_report_is_detected() -> None:
    """A report cut at the cap is a truncation, not a malformed report."""
    from autofix_os.application.scan_service import _report_was_truncated
    from autofix_os.scanners.adapter import ScannerResult, ScannerStatus

    cut = ScannerResult(
        scanner_name="ruff",
        status=ScannerStatus.FAILED.value,
        raw_stdout='[{"code": "F401"' + "\n[TRUNCATED]",
        error="unparsable ruff JSON output",
    )
    whole = ScannerResult(
        scanner_name="ruff",
        status=ScannerStatus.COMPLETED.value,
        raw_stdout='[{"code": "F401"}]',
    )

    assert _report_was_truncated(cut) is True
    assert _report_was_truncated(whole) is False


def test_the_scan_summary_names_the_truncation_and_the_cap() -> None:
    """The scan must say the report was truncated, name the cap - and not
    call a truncated report a tool failure."""
    from autofix_os.application.scan_service import ScanService
    from autofix_os.config.schema import AutoFixConfig

    config = AutoFixConfig()
    cap = int(config.scanners.max_output_bytes)
    service = ScanService(config, Path("."))

    summary = service._summary_text(  # noqa: SLF001 - the summary is the contract
        findings_count=0,
        severity_counts={},
        scanners_run=["ruff"],
        scanners_failed=[],
        scanners_not_run=[],
        scanners_truncated=["ruff"],
        cap=cap,
        clean=False,
    )

    assert "truncated" in summary.lower()
    assert str(cap) in summary
    assert "ruff" in summary
    assert "failed/unavailable scanners" not in summary.lower()
