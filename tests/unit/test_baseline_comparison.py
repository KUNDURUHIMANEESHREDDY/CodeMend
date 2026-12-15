"""Unit tests for the baseline-vs-candidate judging rules.

They drive the real :class:`VerificationEngine` with a fake executor that writes
a JUnit report, so the per-test comparison, the exit-code tolerance and the
judging argv are all exercised without spawning pytest.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from autofix_os.config.schema import AutoFixConfig
from autofix_os.scanners.broker import ExecutionResult
from autofix_os.verification import engine as engine_module
from autofix_os.verification.engine import AttemptVerification, _TestRun
from autofix_os.verification.gate import CheckResult

REPORT = ".autofix-pytest.xml"


def _case(
    name: str,
    file: str,
    classname: str = "",
    *,
    failing: bool = False,
    skipped: bool = False,
) -> str:
    attrs = f'name="{name}" file="{file}"'
    if classname:
        attrs += f' classname="{classname}"'
    body = '<failure message="boom"/>' if failing else ("<skipped/>" if skipped else "")
    return f"<testcase {attrs}>{body}</testcase>"


class _ReportExecutor:
    """Writes a JUnit report into the worktree and returns a chosen exit code."""

    def __init__(self, cases: list[str] | None, exit_code: int = 0, report: bool = True) -> None:
        self.runtime = "process"
        self.cases = cases
        self.exit_code = exit_code
        self.report = report
        self.argv: list[str] = []
        self.timeout: int | None = None

    def python_command(self, *args: str) -> list[str]:
        self.argv = list(args)
        return ["python", *args]

    def run(self, command, cwd, timeout, *, writable: bool = False):  # noqa: ANN001, ANN201
        self.timeout = timeout
        root = Path(cwd)
        if self.report:
            cases = "".join(self.cases or [])
            (root / REPORT).write_text(
                '<?xml version="1.0"?><testsuites><testsuite>'
                + cases
                + "</testsuite></testsuites>",
                encoding="utf-8",
            )
        return ExecutionResult(self.exit_code, "1 passed", "", False, 0.01, list(command))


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


FINDING = SimpleNamespace(category="bug")


# ---------------------------------------------------------------------------
# D1: a collection error (pytest exit 2) still yields usable per-test outcomes
# ---------------------------------------------------------------------------


def test_exit_two_with_a_readable_report_is_a_usable_baseline(tmp_path: Path) -> None:
    cases = [
        _case("test_add", "tests/test_calc.py", "tests.test_calc"),
        _case("test_old", "tests/test_legacy.py", "tests.test_legacy", failing=True),
    ]
    engine = _engine(tmp_path, _ReportExecutor(cases, exit_code=2))
    worktree = _worktree(tmp_path)
    baseline = engine._pytest_run(worktree)
    assert baseline.ok, baseline.error
    check = engine._tests(worktree, FINDING, baseline)  # type: ignore[arg-type]
    assert check.status == "passed", check.output
    assert "pre-existing" in check.output
    assert "test_legacy" in check.output


def test_exit_four_is_still_not_a_usable_baseline(tmp_path: Path) -> None:
    cases = [_case("test_add", "tests/test_calc.py", "tests.test_calc")]
    engine = _engine(tmp_path, _ReportExecutor(cases, exit_code=4))
    assert not engine._pytest_run(_worktree(tmp_path)).ok


# ---------------------------------------------------------------------------
# D3/D9: the verdict follows test identity, not just the failing set
# ---------------------------------------------------------------------------


def test_a_test_missing_from_the_candidate_is_named_and_fails(tmp_path: Path) -> None:
    """A test that is skipped-away instead of failing must not read as a pass."""
    candidate_cases = [_case("test_add", "tests/test_calc.py", "tests.test_calc")]
    engine = _engine(tmp_path, _ReportExecutor(candidate_cases))
    worktree = _worktree(tmp_path)
    baseline = _TestRun(
        failing=frozenset({"tests/test_legacy.py::test_legacy::test_legacy"}),
        executed=2,
        executed_ids=frozenset(
            {
                "tests/test_calc.py::test_calc::test_add",
                "tests/test_legacy.py::test_legacy::test_legacy",
            }
        ),
        exit_code=1,
    )
    check = engine._tests(worktree, FINDING, baseline)  # type: ignore[arg-type]
    assert check.status == "failed", check.output
    assert "missing" in check.output
    assert "test_legacy" in check.output


def test_ids_key_on_the_file_not_the_rootdir_module_path(tmp_path: Path) -> None:
    """Adding tests/__init__.py shifts the JUnit classname; the id must not shift."""
    candidate_cases = [_case("test_old", "tests/test_legacy.py", "test_legacy", failing=True)]
    engine = _engine(tmp_path, _ReportExecutor(candidate_cases))
    worktree = _worktree(tmp_path)
    baseline = _TestRun(
        failing=frozenset({"tests/test_legacy.py::test_legacy::test_old"}),
        executed=1,
        executed_ids=frozenset({"tests/test_legacy.py::test_legacy::test_old"}),
        exit_code=1,
    )
    check = engine._tests(worktree, FINDING, baseline)  # type: ignore[arg-type]
    assert check.status == "passed", check.output
    assert "newly failing (0)" in check.output


# ---------------------------------------------------------------------------
# D4: the report must expose the baseline/candidate detail
# ---------------------------------------------------------------------------


def test_report_exposes_baseline_and_candidate_detail() -> None:
    attempt = AttemptVerification(attempt_id="a", finding_id="f", overall="verified")
    attempt.checks = [
        CheckResult(
            check_type="unit_tests",
            command="pytest",
            status="passed",
            baseline_result="baseline: failing=[t]",
            candidate_result="candidate: failing=[]",
        )
    ]
    payload = attempt.to_dict()["checks"][0]
    assert payload["baseline_result"] == "baseline: failing=[t]"
    assert payload["candidate_result"] == "candidate: failing=[]"


# ---------------------------------------------------------------------------
# D7: the legacy `baseline=None` branch keeps the zero-executed rule
# ---------------------------------------------------------------------------


def test_legacy_branch_without_a_readable_report_is_inconclusive(tmp_path: Path) -> None:
    engine = _engine(tmp_path, _ReportExecutor(None, report=False))
    check = engine._tests(_worktree(tmp_path), FINDING)  # type: ignore[arg-type]
    assert check.status == "inconclusive", check.output


def test_legacy_branch_that_executed_nothing_is_failed(tmp_path: Path) -> None:
    cases = [
        _case("test_add", "tests/test_calc.py", "tests.test_calc", skipped=True),
        _case("test_old", "tests/test_legacy.py", "tests.test_legacy", skipped=True),
    ]
    engine = _engine(tmp_path, _ReportExecutor(cases))
    check = engine._tests(_worktree(tmp_path), FINDING)  # type: ignore[arg-type]
    assert check.status == "failed", check.output


# ---------------------------------------------------------------------------
# B1: the judging interpreter must not import from the worktree at startup
# ---------------------------------------------------------------------------


def test_judging_argv_disables_cwd_injection(tmp_path: Path) -> None:
    cases = [_case("test_add", "tests/test_calc.py", "tests.test_calc")]
    engine = _engine(tmp_path, _ReportExecutor(cases))
    recorder = engine.executor
    engine._tests(_worktree(tmp_path), FINDING)  # type: ignore[arg-type]
    argv = recorder.argv  # type: ignore[attr-defined]
    assert argv[0] == "-P", argv
    assert "pytest" in argv
    assert "pythonpath=." in argv, argv


# ---------------------------------------------------------------------------
# D6: the candidate run inherits what the baseline run left of the budget
# ---------------------------------------------------------------------------


def test_candidate_timeout_is_reduced_by_the_baseline_cost(tmp_path: Path) -> None:
    cases = [_case("test_add", "tests/test_calc.py", "tests.test_calc")]
    recorder = _ReportExecutor(cases)
    engine = _engine(tmp_path, recorder)
    baseline = _TestRun(executed=1, duration=120.0, exit_code=0)
    engine._tests(_worktree(tmp_path), FINDING, baseline)  # type: ignore[arg-type]
    budget = min(900, engine.config.resources.wall_clock_timeout_seconds)
    assert recorder.timeout == budget - 120, recorder.timeout
