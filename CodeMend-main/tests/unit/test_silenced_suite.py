"""A suite that does not collect its own tests proves nothing.

The judging run pins the collection patterns itself, so the set of tests the
suite *should* contain is computable statically, without trusting the
repository's pytest configuration. A file that defines tests but contributes
fewer collected ids than it defines means the suite is silenced - by a
pre-existing ``conftest.py`` that skips a module, xfails a test or drops a
file - and the baseline of such a run cannot certify anything.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from autofix_os.config.schema import AutoFixConfig
from autofix_os.scanners.broker import ExecutionResult
from autofix_os.verification import engine as engine_module

REPORT = ".autofix-pytest.xml"
FINDING = SimpleNamespace(category="bug")

#: A file that defines three tests and is collected as one: the classic
#: silenced module.
SILENCED_MODULE = '''\
def test_add():
    assert True


def test_sub():
    assert True


def test_mul():
    assert True
'''


def _case(name: str, outcome: str = "passed", file: str = "tests/test_calc.py") -> str:
    body = {"failed": '<failure message="boom"/>', "skipped": "<skipped/>"}.get(outcome, "")
    return f'<testcase name="{name}" file="{file}" classname="test_calc">{body}</testcase>'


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


def _worktree(tmp_path: Path, source: str = SILENCED_MODULE) -> Path:
    worktree = tmp_path / "wt"
    (worktree / "tests").mkdir(parents=True)
    (worktree / "tests" / "test_calc.py").write_text(source, encoding="utf-8")
    return worktree


def _compare(tmp_path: Path, baseline_cases: list[str], candidate_cases: list[str], source: str = SILENCED_MODULE):
    """Run the baseline and the candidate through the real engine and compare them."""
    engine = _engine(tmp_path, _ReportExecutor([baseline_cases, candidate_cases]))
    worktree = _worktree(tmp_path, source)
    baseline = engine._pytest_run(worktree)
    return engine._tests(worktree, FINDING, baseline)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# The silenced suite
# ---------------------------------------------------------------------------


def test_a_suite_that_collects_only_part_of_itself_is_inconclusive(tmp_path: Path) -> None:
    """A conftest that silences a module makes the baseline prove nothing."""
    check = _compare(tmp_path, [_case("test_add")], [_case("test_add")])
    assert check.status == "inconclusive", check.output
    assert "tests/test_calc.py" in check.output
    assert "defines 3" in check.output
    assert "collected 1" in check.output


def test_a_suite_that_collects_nothing_at_all_is_inconclusive(tmp_path: Path) -> None:
    """Not one collected id out of three defined tests."""
    check = _compare(tmp_path, [], [])
    assert check.status == "inconclusive", check.output
    assert "tests/test_calc.py" in check.output


# ---------------------------------------------------------------------------
# No false positives
# ---------------------------------------------------------------------------


def test_a_suite_that_collects_its_tests_is_not_flagged(tmp_path: Path) -> None:
    cases = [_case("test_add"), _case("test_sub"), _case("test_mul")]
    check = _compare(tmp_path, cases, cases)
    assert check.status == "passed", check.output


def test_an_individually_skipped_test_still_counts_as_collected(tmp_path: Path) -> None:
    """A skipped test is still collected as one id, so it is not a silence."""
    cases = [_case("test_add"), _case("test_sub", outcome="skipped"), _case("test_mul")]
    check = _compare(tmp_path, cases, cases)
    assert check.status == "passed", check.output


def test_a_class_that_opts_out_of_collection_is_not_counted(tmp_path: Path) -> None:
    """``__test__ = False`` means pytest never collects the class."""
    source = '''\
class TestIgnored:
    __test__ = False

    def test_one(self):
        assert True

    def test_two(self):
        assert True


def test_add():
    assert True
'''
    cases = [_case("test_add")]
    check = _compare(tmp_path, cases, cases, source)
    assert check.status == "passed", check.output


def test_a_version_guarded_test_is_not_counted(tmp_path: Path) -> None:
    """A test defined inside a conditional is not a silenced test."""
    source = '''\
import sys

if sys.version_info >= (3, 99):

    def test_future():
        assert True


def test_add():
    assert True
'''
    cases = [_case("test_add")]
    check = _compare(tmp_path, cases, cases, source)
    assert check.status == "passed", check.output


def test_a_parametrized_test_collects_more_ids_than_it_defines(tmp_path: Path) -> None:
    """More collected ids than defined tests is the normal case, not a silence."""
    source = '''\
import pytest


@pytest.mark.parametrize("value", [1, 2, 3])
def test_add(value):
    assert value
'''
    cases = [_case("test_add[1]"), _case("test_add[2]"), _case("test_add[3]")]
    check = _compare(tmp_path, cases, cases, source)
    assert check.status == "passed", check.output


# ---------------------------------------------------------------------------
# The runtime the judging suite ran under
# ---------------------------------------------------------------------------


def test_the_judging_runtime_is_surfaced_in_the_check_details(tmp_path: Path) -> None:
    """A repair certified in trusted-local mode says so in the report."""
    cases = [_case("test_add"), _case("test_sub"), _case("test_mul")]
    check = _compare(tmp_path, cases, cases)
    assert "runtime=process" in check.output
    assert "trusted-local" in check.output
