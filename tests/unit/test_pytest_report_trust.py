"""The JUnit report is untrusted input: it is written where candidate code runs.

The judging pytest run executes the candidate repository's tests inside the
sandbox worktree and writes ``.autofix-pytest.xml`` there. Candidate code
(``conftest.py``, a test, a plugin) can therefore replace that file with
anything before the host parses it. The host parser must treat it as hostile:
bounded, regular-file only, and free of DTD/entity constructs that XML
parsers expand.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from autofix_os.config.schema import AutoFixConfig
from autofix_os.scanners.broker import ExecutionResult
from autofix_os.verification import engine as engine_module

REPORT = ".autofix-pytest.xml"
FINDING = SimpleNamespace(category="bug")


class _RawReportExecutor:
    """Writes one raw report payload per run, exactly as given."""

    runtime = "process"

    def __init__(self, payloads: list[bytes]) -> None:
        self.payloads = list(payloads)

    def python_command(self, *args: str) -> list[str]:
        return ["python", *args]

    def run(self, command, cwd, timeout, *, writable: bool = False):  # noqa: ANN001, ANN201
        payload = self.payloads.pop(0) if self.payloads else b""
        (Path(cwd) / REPORT).write_bytes(payload)
        return ExecutionResult(0, "ok", "", False, 0.01, list(command))


def _engine(tmp_path: Path, executor: object) -> engine_module.VerificationEngine:
    engine = engine_module.VerificationEngine(
        AutoFixConfig(), tmp_path / "artifacts", tmp_path / "worktrees"
    )
    engine.executor = executor  # type: ignore[assignment]
    return engine


def _worktree(tmp_path: Path) -> Path:
    worktree = tmp_path / "wt"
    (worktree / "tests").mkdir(parents=True)
    (worktree / "tests" / "test_calc.py").write_text("assert True\n", encoding="utf-8")
    return worktree


def _run_with(tmp_path: Path, payload: bytes):  # noqa: ANN202
    engine = _engine(tmp_path, _RawReportExecutor([payload]))
    return engine._pytest_run(_worktree(tmp_path))


def test_a_report_with_an_entity_definition_is_rejected(tmp_path: Path) -> None:
    """DTD/entity constructs are refused before the parser can expand them."""
    payload = (
        b'<?xml version="1.0"?>'
        b'<!DOCTYPE testsuites [<!ENTITY boom "expanded">]>'
        b"<testsuites><testsuite><testcase name=\"test_x\">&boom;</testcase></testsuite></testsuites>"
    )
    run = _run_with(tmp_path, payload)
    assert run.error is not None
    assert "no readable JUnit report" in run.error
    assert run.collected == {}


def test_an_oversized_report_is_rejected(tmp_path: Path) -> None:
    """The host must not read an unbounded file written by candidate code."""
    limit = engine_module._MAX_TEST_REPORT_BYTES
    payload = b"<testsuites><testsuite>" + b" " * (limit + 1) + b"</testsuite></testsuites>"
    run = _run_with(tmp_path, payload)
    assert run.error is not None
    assert "no readable JUnit report" in run.error


def test_a_symlinked_report_is_rejected(tmp_path: Path) -> None:
    """A symlink can point the host at a device or a file outside the worktree."""
    worktree = _worktree(tmp_path)
    outside = tmp_path / "outside.xml"
    outside.write_text("<testsuites/>", encoding="utf-8")
    try:
        (worktree / REPORT).symlink_to(outside)
    except OSError:
        pytest.skip("creating symlinks requires a privilege this host does not grant")

    class _NoWriteExecutor(_RawReportExecutor):
        def run(self, command, cwd, timeout, *, writable: bool = False):  # noqa: ANN001, ANN201
            return ExecutionResult(0, "ok", "", False, 0.01, list(command))

    engine = _engine(tmp_path, _NoWriteExecutor([]))
    run = engine._pytest_run(worktree)
    assert run.error is not None
    assert "no readable JUnit report" in run.error


def test_a_normal_report_is_still_parsed(tmp_path: Path) -> None:
    """The hardening must not reject a legitimate pytest report."""
    payload = (
        b'<?xml version="1.0"?><testsuites><testsuite>'
        b'<testcase name="test_ok" file="tests/test_calc.py" classname="test_calc"/>'
        b"</testsuite></testsuites>"
    )
    run = _run_with(tmp_path, payload)
    assert not run.error
    assert run.collected == {"tests/test_calc.py::test_calc::test_ok": "passed"}
