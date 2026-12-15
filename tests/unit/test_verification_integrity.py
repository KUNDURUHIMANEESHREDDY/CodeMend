"""Regression guards for the verification-integrity findings (F1, F4, F5).

These pin the three ways a dishonest or broken patch could previously be labelled
``verified``:

* F1 - the patch rewrites the test suite that grades it.
* F4 - a terminal task state (``cancelled``) was overwritten with the result.
* F5 - the offending rule was "fixed" by moving it to another file.
"""

from __future__ import annotations

import contextlib
import inspect
from pathlib import Path
from types import SimpleNamespace

from autofix_os.config.schema import AutoFixConfig
from autofix_os.scanners.adapter import ScannerResult, ScannerStatus
from autofix_os.verification import engine as engine_module


def _engine(tmp_path: Path) -> engine_module.VerificationEngine:
    return engine_module.VerificationEngine(
        AutoFixConfig(), tmp_path / "artifacts", tmp_path / "worktrees"
    )


def test_diff_policy_rejects_a_patch_that_edits_its_own_tests(tmp_path: Path) -> None:
    worktree = tmp_path / "worktree"
    (worktree / "tests").mkdir(parents=True)
    (worktree / "tests" / "test_calc.py").write_text("assert True\n", encoding="utf-8")
    (worktree / "app.py").write_text("x = 1\n", encoding="utf-8")
    diff = (
        "--- a/app.py\n"
        "+++ b/app.py\n"
        "@@ -1 +1 @@\n"
        "-x = 1\n"
        "+x = 2\n"
        "--- a/tests/test_calc.py\n"
        "+++ b/tests/test_calc.py\n"
        "@@ -1 +1 @@\n"
        "-assert True\n"
        "+assert False\n"
    )
    check = _engine(tmp_path)._diff_policy(diff, worktree, ["app.py", "tests/test_calc.py"])
    assert check.status == "failed"
    assert "protected file" in check.output


def test_diff_policy_allows_protected_edits_when_the_operator_opts_out(tmp_path: Path) -> None:
    """The operator may relax the extra paths it configured itself.

    The always-protected core (the test tree, the runner configuration) is
    not relaxable; that rule is covered by the security tests.
    """
    config = AutoFixConfig()
    config.policy.forbid_protected_path_edits = False
    engine = engine_module.VerificationEngine(
        config, tmp_path / "artifacts", tmp_path / "worktrees"
    )
    worktree = tmp_path / "worktree"
    worktree.mkdir(parents=True)
    (worktree / "repofix.toml").write_text("x = 1\n", encoding="utf-8")
    diff = (
        "--- a/repofix.toml\n"
        "+++ b/repofix.toml\n"
        "@@ -1 +1 @@\n"
        "-x = 1\n"
        "+x = 2\n"
    )
    assert engine._diff_policy(diff, worktree, ["repofix.toml"]).status == "passed"
    # Without the opt-out the very same edit is rejected: the opt-out is what
    # makes the difference.
    strict = engine_module.VerificationEngine(
        AutoFixConfig(), tmp_path / "artifacts-strict", tmp_path / "worktrees-strict"
    )
    assert strict._diff_policy(diff, worktree, ["repofix.toml"]).status == "failed"


def test_finalize_never_forces_a_terminal_task_state() -> None:
    """F4: the assignment that resurrected a cancelled task must not come back."""
    source = inspect.getsource(engine_module.VerificationEngine._finalize)
    assert "task.status = target" not in source
    assert "can_transition(task.status, target)" in source


def test_origin_rescan_rejects_a_rule_that_only_moved(monkeypatch, tmp_path: Path) -> None:
    """F5: deleting the offending line and re-adding it elsewhere is not a fix."""
    worktree = tmp_path / "worktree"
    worktree.mkdir()

    class _Adapter:
        name = "ruff"

        def is_available(self) -> bool:
            return True

        def run(self, path: str, timeout: int | None = None) -> ScannerResult:
            return ScannerResult(
                scanner_name="ruff",
                status=ScannerStatus.COMPLETED.value,
                findings=[{"file_path": "b.py", "rule_id": "F401"}],
            )

    class _Query:
        def filter(self, *args: object, **kwargs: object) -> _Query:
            return self

        def count(self) -> int:
            return 1

    class _Db:
        def query(self, *args: object, **kwargs: object) -> _Query:
            return _Query()

    monkeypatch.setattr(engine_module, "build_scanner", lambda *args, **kwargs: _Adapter())
    check = _engine(tmp_path)._origin_rescan(
        _Db(),  # type: ignore[arg-type]
        SimpleNamespace(analysis_run_id="run-1"),
        SimpleNamespace(source_scanner="ruff", file_path="a.py", rule_id="F401"),
        worktree,
    )
    assert check.status == "failed"
    assert "baseline 1" in check.output

def test_the_scanner_rescan_runs_inside_the_sandbox_seam_scope(
    monkeypatch, tmp_path: Path
) -> None:
    """The verification rescan must run inside the seam scope.

    With a container runtime in force the scanner binary has to run in the
    sandbox instead of on the host; the seam scope is what makes the adapter
    route it there.
    """

    class _Adapter:
        name = "ruff"

        def is_available(self) -> bool:
            return True

        def run(self, path: str, timeout: int | None = None) -> ScannerResult:
            return ScannerResult(
                scanner_name="ruff",
                status=ScannerStatus.COMPLETED.value,
                findings=[],
            )

    class _Query:
        def filter(self, *args: object, **kwargs: object) -> _Query:
            return self

        def count(self) -> int:
            return 0

    class _Db:
        def query(self, *args: object, **kwargs: object) -> _Query:
            return _Query()

    entered: list[object] = []

    @contextlib.contextmanager
    def _scope(executor: object):
        entered.append(executor)
        yield None

    monkeypatch.setattr(engine_module, "scanner_seam_scope", _scope, raising=False)
    monkeypatch.setattr(engine_module, "build_scanner", lambda *args, **kwargs: _Adapter())
    engine = _engine(tmp_path)
    worktree = tmp_path / "worktree"
    worktree.mkdir()
    engine._origin_rescan(
        _Db(),  # type: ignore[arg-type]
        SimpleNamespace(analysis_run_id="run-1"),
        SimpleNamespace(source_scanner="ruff", file_path="a.py", rule_id="F401"),
        worktree,
    )
    assert entered == [engine.executor]


# ---------------------------------------------------------------------------
# N1: a verified patch must be stored byte-for-byte
# ---------------------------------------------------------------------------


def test_verified_patch_artifact_is_stored_unredacted() -> None:
    """A redacted diff cannot be re-applied; the checksum would attest the damage."""
    source = inspect.getsource(engine_module.VerificationEngine._finalize)
    assert source.count('artifact_type="verified_patch"') == 2
    assert source.count("redact=False") == 2


def test_unredacted_artifact_round_trips_byte_for_byte(tmp_path: Path) -> None:
    from sqlalchemy.orm import Session

    from autofix_os.artifacts.registry import ArtifactRegistry, compute_sha256
    from autofix_os.db.session import engine as db_engine

    diff = (
        "--- a/auth.py\n"
        "+++ b/auth.py\n"
        "@@ -1 +1 @@\n"
        '-API_KEY = "ghp_' + "A" * 24 + '"\n'
        "+API_KEY = None\n"
    )
    registry = ArtifactRegistry(tmp_path / "artifacts")
    with Session(db_engine) as session:
        artifact = registry.save_artifact(
            session,
            run_id="run-n1",
            artifact_type="verified_patch",
            content=diff,
            redact=False,
        )
        stored = Path(artifact.path).read_text(encoding="utf-8")
        assert stored == diff
        assert artifact.checksum_sha256 == compute_sha256(diff)
        assert artifact.redaction_state == "raw"


class _PytestRecorder:
    """Stands in for the executor: records argv, reports success."""

    runtime = "process"

    def __init__(self) -> None:
        self.argv: list[str] = []

    def python_command(self, *args: str) -> list[str]:
        return list(args)

    def run(self, command: list[str], **kwargs: object) -> object:
        self.argv = list(command)
        self._write_report(kwargs.get("cwd"))
        return SimpleNamespace(exit_code=0, stdout="1 passed", stderr="", timed_out=False)

    def _write_report(self, cwd: object) -> None:
        """Leave behind the JUnit report a real pytest run would write.

        The engine reads that report to classify the per-test outcomes; with
        no report the check is inconclusive, never a pass.
        """
        if not isinstance(cwd, Path):
            return
        (cwd / engine_module._TEST_REPORT).write_text(
            '<?xml version="1.0"?><testsuites><testsuite>'
            '<testcase classname="test_a" name="test_a" file="tests/test_a.py"/>'
            "</testsuite></testsuites>",
            encoding="utf-8",
        )


def test_pytest_run_ignores_the_repository_pytest_config(tmp_path: Path) -> None:
    """A1: ``addopts = --collect-only`` must not let a repo neuter its own tests."""
    worktree = tmp_path / "wt"
    (worktree / "tests").mkdir(parents=True)
    (worktree / "tests" / "test_a.py").write_text("assert True\n", encoding="utf-8")
    (worktree / "pyproject.toml").write_text(
        '[tool.pytest.ini_options]\naddopts = "--collect-only -q"\n', encoding="utf-8"
    )
    engine = _engine(tmp_path)
    recorder = _PytestRecorder()
    engine.executor = recorder  # type: ignore[assignment]

    check = engine._tests(worktree, SimpleNamespace(category="bug"))  # type: ignore[arg-type]

    assert check.status == "passed"
    joined = " ".join(recorder.argv)
    assert "-o addopts=" in joined
    assert "python_files=test_*.py *_test.py" in joined
    # An explicit path is what stops `testpaths` from redirecting the run.
    assert recorder.argv[-1] == "tests"


def test_verification_can_conclude_without_a_rescan_step() -> None:
    """A2: no verifying -> verified edge left every repaired task stuck in verifying."""
    from autofix_os.orchestration.state_machine import can_transition

    assert can_transition("verifying", "verified")
    assert can_transition("verifying", "stale")

def test_operator_protected_paths_are_enforced_in_addition_to_the_core_set(
    tmp_path: Path,
) -> None:
    """S1: ``policy.protected_paths`` was parsed and then silently ignored.

    The operator's list must be enforced *in addition to* the built-in core set
    (which cannot be removed), and the rejection must name the path.
    """
    worktree = tmp_path / "worktree"
    (worktree / "docs").mkdir(parents=True)
    (worktree / "docs" / "guide.md").write_text("old\n", encoding="utf-8")
    (worktree / "tests").mkdir(parents=True)
    (worktree / "tests" / "test_calc.py").write_text("assert True\n", encoding="utf-8")
    config = AutoFixConfig.model_validate({"policy": {"protected_paths": ["docs/**"]}})
    engine = engine_module.VerificationEngine(
        config, tmp_path / "artifacts", tmp_path / "worktrees"
    )

    docs_diff = (
        "--- a/docs/guide.md\n"
        "+++ b/docs/guide.md\n"
        "@@ -1 +1 @@\n"
        "-old\n"
        "+new\n"
    )
    docs_check = engine._diff_policy(docs_diff, worktree, ["docs/guide.md"])
    assert docs_check.status == "failed"
    assert "docs/guide.md" in docs_check.output
    assert "protected file" in docs_check.output

    # Adding an entry must not narrow the built-in set.
    tests_diff = (
        "--- a/tests/test_calc.py\n"
        "+++ b/tests/test_calc.py\n"
        "@@ -1 +1 @@\n"
        "-assert True\n"
        "+assert True  # edit\n"
    )
    assert engine._diff_policy(tests_diff, worktree, ["tests/test_calc.py"]).status == "failed"


def test_binary_patch_is_rejected_unless_policy_names_its_extension(tmp_path: Path) -> None:
    """S5: a patch could add an opaque binary; ``allow_binary_changes`` was unread."""
    worktree = tmp_path / "worktree"
    worktree.mkdir()
    binary_diff = (
        "diff --git a/assets/logo.png b/assets/logo.png\n"
        "new file mode 100644\n"
        "index 0000000..1111111\n"
        "Binary files /dev/null and b/assets/logo.png differ\n"
    )

    engine = _engine(tmp_path)
    rejected = engine._diff_policy(binary_diff, worktree, ["assets/logo.png"])
    assert rejected.status == "failed"
    assert "assets/logo.png" in rejected.output
    assert "binary" in rejected.output.lower()

    # allow_binary_changes=true without an explicit extension still rejects.
    config = AutoFixConfig()
    config.policy.allow_binary_changes = True
    engine = engine_module.VerificationEngine(
        config, tmp_path / "artifacts", tmp_path / "worktrees"
    )
    unnamed = engine._diff_policy(binary_diff, worktree, ["assets/logo.png"])
    assert unnamed.status == "failed"
    assert "allowed_binary_extensions" in unnamed.output

    # Only a named extension passes.
    config.policy.allowed_binary_extensions = [".png"]
    engine = engine_module.VerificationEngine(
        config, tmp_path / "artifacts", tmp_path / "worktrees"
    )
    assert engine._diff_policy(binary_diff, worktree, ["assets/logo.png"]).status == "passed"


def test_binary_content_is_detected_without_a_binary_filename(tmp_path: Path) -> None:
    """Detection is over the candidate patch content, not the filename alone."""
    worktree = tmp_path / "worktree"
    worktree.mkdir()
    nul_diff = (
        "--- a/data/blob.dat\n"
        "+++ b/data/blob.dat\n"
        "@@ -1 +1 @@\n"
        "-old\n"
        "+new\x00bytes\n"
    )
    check = _engine(tmp_path)._diff_policy(nul_diff, worktree, ["data/blob.dat"])
    assert check.status == "failed"
    assert "data/blob.dat" in check.output
    assert "NUL" in check.output
