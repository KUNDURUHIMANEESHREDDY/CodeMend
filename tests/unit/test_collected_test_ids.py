"""The collected-test-id baseline: a silenced or dropped test is a regression.

A repository's own ``conftest.py`` can skip or xfail a test, or drop it from
collection, and a patch cannot change that file - it is always protected. The
comparison therefore has to look at the *collected* tests and their outcomes,
not only at the failing ones: a test the base commit ran and the candidate no
longer runs is a regression, never an improvement.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from autofix_os.config.schema import AutoFixConfig
from autofix_os.scanners.broker import ExecutionResult
from autofix_os.verification import engine as engine_module

REPORT = ".autofix-pytest.xml"
FINDING = SimpleNamespace(category="bug")

#: The body a JUnit ``testcase`` carries for each outcome.
_BODIES = {
    "failed": '<failure message="boom"/>',
    "skipped": "<skipped/>",
    "error": '<error message="boom"/>',
}


def _case(
    name: str,
    outcome: str = "passed",
    file: str = "tests/test_calc.py",
    classname: str = "test_calc",
) -> str:
    """One ``testcase`` element of a JUnit report."""
    attrs = f'name="{name}" file="{file}" classname="{classname}"'
    return f"<testcase {attrs}>{_BODIES.get(outcome, '')}</testcase>"


class _ReportExecutor:
    """Writes one JUnit report per run: the first is the baseline, the next the candidate."""

    runtime = "process"

    def __init__(self, reports: list[list[str]]) -> None:
        self.reports = [list(report) for report in reports]
        self.argv: list[str] = []

    def python_command(self, *args: str) -> list[str]:
        self.argv = list(args)
        return ["python", *args]

    def run(self, command, cwd, timeout, *, writable: bool = False):  # noqa: ANN001, ANN201
        cases = self.reports.pop(0) if self.reports else []
        (Path(cwd) / REPORT).write_text(
            '<?xml version="1.0"?><testsuites><testsuite>'
            + "".join(cases)
            + "</testsuite></testsuites>",
            encoding="utf-8",
        )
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


def _compare(tmp_path: Path, baseline_cases: list[str], candidate_cases: list[str]):
    """Run the baseline and the candidate through the real engine and compare them."""
    engine = _engine(tmp_path, _ReportExecutor([baseline_cases, candidate_cases]))
    worktree = _worktree(tmp_path)
    baseline = engine._pytest_run(worktree)
    return engine._tests(worktree, FINDING, baseline)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# The collected map itself
# ---------------------------------------------------------------------------


def test_the_run_records_the_outcome_of_every_collected_test(tmp_path: Path) -> None:
    """The baseline must know what happened to every test it collected."""
    cases = [
        _case("test_pass"),
        _case("test_fail", outcome="failed"),
        _case("test_skip", outcome="skipped"),
        _case("test_error", outcome="error"),
    ]
    engine = _engine(tmp_path, _ReportExecutor([cases]))
    run = engine._pytest_run(_worktree(tmp_path))
    assert run.collected == {
        "tests/test_calc.py::test_calc::test_pass": "passed",
        "tests/test_calc.py::test_calc::test_fail": "failed",
        "tests/test_calc.py::test_calc::test_skip": "skipped",
        "tests/test_calc.py::test_calc::test_error": "error",
    }


# ---------------------------------------------------------------------------
# A silenced or dropped test is a regression
# ---------------------------------------------------------------------------


def test_a_test_the_candidate_skips_is_a_named_regression(tmp_path: Path) -> None:
    """A hostile conftest that skips a passing test must not pass the gate."""
    baseline_cases = [_case("test_add"), _case("test_legacy")]
    candidate_cases = [_case("test_add"), _case("test_legacy", outcome="skipped")]
    check = _compare(tmp_path, baseline_cases, candidate_cases)
    assert check.status == "failed", check.output
    assert "silenced" in check.output
    assert "test_legacy" in check.output


def test_a_test_dropped_from_collection_is_a_named_regression(tmp_path: Path) -> None:
    """A test the candidate no longer collects is gone, not passing."""
    baseline_cases = [_case("test_add"), _case("test_legacy")]
    candidate_cases = [_case("test_add")]
    check = _compare(tmp_path, baseline_cases, candidate_cases)
    assert check.status == "failed", check.output
    assert "test_legacy" in check.output


def test_a_baseline_failure_the_candidate_drops_is_not_newly_passing(tmp_path: Path) -> None:
    """Deleting the failing test must not read as an improvement."""
    baseline_cases = [_case("test_add"), _case("test_legacy", outcome="failed")]
    candidate_cases = [_case("test_add")]
    check = _compare(tmp_path, baseline_cases, candidate_cases)
    assert check.status == "failed", check.output
    assert "newly passing (0)" in check.output
    assert "test_legacy" in check.output


def test_a_test_skipped_in_both_runs_is_not_a_regression(tmp_path: Path) -> None:
    """A test that was already skipped at the base commit is not the candidate's doing."""
    baseline_cases = [_case("test_add"), _case("test_legacy", outcome="skipped")]
    candidate_cases = [_case("test_add"), _case("test_legacy", outcome="skipped")]
    check = _compare(tmp_path, baseline_cases, candidate_cases)
    assert check.status == "passed", check.output


def test_a_new_test_in_the_candidate_is_fine(tmp_path: Path) -> None:
    """The candidate may add tests; only vanished or silenced ones are regressions."""
    baseline_cases = [_case("test_add")]
    candidate_cases = [_case("test_add"), _case("test_new")]
    check = _compare(tmp_path, baseline_cases, candidate_cases)
    assert check.status == "passed", check.output
