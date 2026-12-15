"""The scanner output cap must be the configured one, and truncation visible.

A real scan of this repository produced 2.25 MB of bandit JSON. The runner cut
it at its 1,000,000-byte default in the MIDDLE of the JSON document, and the
adapter reported "malformed-output" -- a wrong diagnosis: the tool did not
print garbage, the report was truncated. Worse, the operator's configured
``scanners.max_output_bytes`` (10 MB in the shipped config) never applied on
that path at all, so the setting was inert.

These tests pin the repaired contract: the declared cap is the one that
applies, the runner says when it cut the output, and a JSON adapter reports a
truncated report as truncated instead of blaming the tool.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from autofix_os.scanners import broker
from autofix_os.scanners.bandit_adapter import SPEC as BANDIT_SPEC
from autofix_os.scanners.bandit_adapter import BanditAdapter
from autofix_os.scanners.broker import ExecutionResult
from autofix_os.scanners.ruff_adapter import SPEC as RUFF_SPEC
from autofix_os.scanners.ruff_adapter import RuffAdapter

#: The cap the shipped configuration declares.
CONFIGURED_CAP = 10_000_000

#: The cap the runner used to hard-code, which cut a real report in half.
OLD_HARDCODED_CAP = 1_000_000


def _child(count: int, *, stream: str = "stdout") -> list[str]:
    """A child that writes *count* bytes to stdout or stderr."""
    return [
        sys.executable,
        "-c",
        f"import sys; sys.{stream}.buffer.write(b'x' * {count}); sys.{stream}.flush()",
    ]


def _result(
    *,
    stdout: str = "",
    stderr: str = "",
    exit_code: int = 0,
    truncated: bool = False,
    command: list[str] | None = None,
) -> ExecutionResult:
    """An ``ExecutionResult`` that carries the truncation flag."""
    result = ExecutionResult(
        exit_code=exit_code,
        stdout=stdout,
        stderr=stderr,
        timed_out=False,
        duration_seconds=0.01,
        command=command or ["scanner"],
    )
    # The flag is part of the contract; set it explicitly so the test states
    # the expected shape even against the old dataclass.
    result.truncated = truncated  # type: ignore[attr-defined]
    return result


class _RecordingBroker:
    """A broker that records the cap it was given and answers with a result."""

    def __init__(self, result: ExecutionResult | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self._result = result

    def run_command(
        self, command: list[str], cwd: Path, timeout: int = 300, **kwargs: Any
    ) -> ExecutionResult:
        self.calls.append({"command": list(command), **kwargs})
        if self._result is not None and "--version" not in command:
            return self._result
        return _result(stdout="tool 1.0\n", command=list(command))


def test_the_runner_reports_that_it_truncated_the_output(tmp_path: Path) -> None:
    """A cut output is flagged, not silently shortened."""
    result = broker.run_command(
        _child(5000), cwd=tmp_path, timeout=30, max_output_bytes=1000
    )

    assert result.truncated is True
    assert result.stdout.endswith("[TRUNCATED]")
    assert len(result.stdout) <= 1000 + len("\n[TRUNCATED]")


def test_the_declared_cap_is_the_one_that_applies(tmp_path: Path) -> None:
    """A report larger than the old hard-coded cap is no longer cut."""
    count = 1_500_000
    result = broker.run_command(_child(count), cwd=tmp_path, timeout=60)

    assert result.truncated is False
    assert len(result.stdout) == count
    assert count > OLD_HARDCODED_CAP


def test_the_same_cap_applies_to_stderr(tmp_path: Path) -> None:
    """stderr is capped by the same number, and flagged the same way."""
    result = broker.run_command(
        _child(5000, stream="stderr"),
        cwd=tmp_path,
        timeout=30,
        max_output_bytes=1000,
    )

    assert result.truncated is True
    assert len(result.stderr) <= 1000 + len("\n[TRUNCATED]")


def test_the_adapter_passes_its_declared_cap_to_the_runner() -> None:
    """The runner receives the declared cap, not the old hard-coded one."""
    recorder = _RecordingBroker()

    BanditAdapter(broker=recorder).is_available()
    RuffAdapter(broker=recorder).is_available()

    caps = [call.get("max_output_bytes") for call in recorder.calls]
    assert caps, "the adapter must tell the runner which cap applies"
    assert all(cap == CONFIGURED_CAP for cap in caps), caps
    assert OLD_HARDCODED_CAP not in caps


def test_a_truncated_bandit_report_is_reported_as_truncated() -> None:
    """A cut report is a truncation, not a malformed report."""
    cut = json.dumps({"results": []})[:10]
    broker_double = _RecordingBroker(
        _result(stdout=cut + "\n[TRUNCATED]", exit_code=1, truncated=True)
    )
    adapter = BanditAdapter(broker=broker_double)

    result = adapter.run(str(Path.cwd()), languages={"python": 1.0})

    assert result.status == "failed"
    assert result.reason == "truncated-output"
    assert str(CONFIGURED_CAP) in (result.error or "")


def test_a_complete_but_unparsable_bandit_report_stays_malformed() -> None:
    """A complete report that does not parse is still malformed output."""
    broker_double = _RecordingBroker(
        _result(stdout="not json at all", exit_code=1, truncated=False)
    )
    adapter = BanditAdapter(broker=broker_double)

    result = adapter.run(str(Path.cwd()), languages={"python": 1.0})

    assert result.status == "failed"
    assert result.reason == "malformed-output"


def test_a_truncated_ruff_report_is_reported_as_truncated() -> None:
    """The same distinction for the ruff adapter."""
    cut = json.dumps([{"code": "F401"}])[:10]
    broker_double = _RecordingBroker(
        _result(stdout=cut + "\n[TRUNCATED]", exit_code=1, truncated=True)
    )
    adapter = RuffAdapter(broker=broker_double)

    result = adapter.run(str(Path.cwd()), languages={"python": 1.0})

    assert result.status == "failed"
    assert result.reason == "truncated-output"
    assert str(CONFIGURED_CAP) in (result.error or "")


def test_the_operator_configured_cap_reaches_the_adapter() -> None:
    """The configured cap must reach the adapter, not stop at the runner.

    ``config.scanners.max_output_bytes`` was inert: the registry built every
    adapter without a cap, so whatever the operator configured never reached
    the tool. The adapter is the only place that can carry it.
    """
    from autofix_os.config.schema import AutoFixConfig
    from autofix_os.scanners.registry import select_scanners

    config = AutoFixConfig()
    config.scanners.max_output_bytes = 12_345

    adapters, unknown = select_scanners(
        ["ruff"],
        config.scanners.tool_paths,
        config.scanners.max_output_bytes,
    )

    assert not unknown
    assert len(adapters) == 1
    inner = getattr(adapters[0], "_adapter", adapters[0])
    assert inner.max_output_bytes == 12_345


def test_a_complete_but_unparsable_ruff_report_stays_malformed() -> None:
    """A complete report that does not parse is still malformed output."""
    broker_double = _RecordingBroker(
        _result(stdout="not json at all", exit_code=1, truncated=False)
    )
    adapter = RuffAdapter(broker=broker_double)

    result = adapter.run(str(Path.cwd()), languages={"python": 1.0})

    assert result.status == "failed"
    assert result.reason == "malformed-output"


def test_the_declared_caps_match_the_shipped_configuration() -> None:
    """The declared caps are the configured ones, not the old default."""
    assert BANDIT_SPEC.max_output_bytes == CONFIGURED_CAP
    assert RUFF_SPEC.max_output_bytes == CONFIGURED_CAP
