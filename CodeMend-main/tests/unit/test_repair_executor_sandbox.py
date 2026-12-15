"""The legacy repair executor runs repository tests through the sandbox seam.

`orchestration/repair_executor.py` used to shell out to `pytest` on the host,
so `sandbox.runtime = "docker"` was a label on that path rather than an
enforceable control. These tests prove the routing (the suite is handed to the
executor, never to a host runner) and the fail-closed preflight (an unusable
container runtime refuses the repair before the worktree exists).
"""

from __future__ import annotations

import inspect
import subprocess
from pathlib import Path
from typing import Any

import pytest

from autofix_os.config.schema import AutoFixConfig
from autofix_os.db.models import (
    Finding as FindingORM,
)
from autofix_os.db.models import RepairTask, Repository
from autofix_os.db.session import get_session
from autofix_os.domain.errors import SandboxError
from autofix_os.orchestration import repair_executor as repair_executor_module
from autofix_os.orchestration.repair_executor import execute_repair
from autofix_os.sandbox import preflight
from autofix_os.sandbox.preflight import ContainerProbe
from autofix_os.scanners.broker import ExecutionResult

PATCH = """--- a/calc.py
+++ b/calc.py
@@ -1,2 +1,2 @@
 def add(a, b):
-    return a + b
+    return int(a) + int(b)
"""


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    path.mkdir()
    _git(path, "init", "-q")
    _git(path, "config", "user.email", "unit@autofix.test")
    _git(path, "config", "user.name", "Unit")
    _git(path, "config", "core.autocrlf", "false")
    (path / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8", newline="\n")
    tests = path / "tests"
    tests.mkdir()
    (tests / "test_calc.py").write_text(
        "from calc import add\n\ndef test_add():\n    assert add(2, 3) == 5\n", encoding="utf-8", newline="\n"
    )
    _git(path, "add", ".")
    _git(path, "commit", "-q", "-m", "seed")
    return path


def _seed_task(db: Any, repo: Path) -> str:
    repository = Repository(
        provider="local",
        display_name="sandbox-fixture",
        canonical_location=str(repo),
        status="active",
    )
    db.add(repository)
    db.flush()
    finding = FindingORM(
        repository_id=repository.id,
        fingerprint="fp-sandbox",
        category="code_quality",
        rule_id="RULE-SANDBOX",
        title="Type-unsafe addition",
        severity="low",
        confidence="high",
        status="in-repair",
        source_scanner="ruff",
        file_path="calc.py",
    )
    db.add(finding)
    db.flush()
    task = RepairTask(
        finding_id=finding.id,
        base_commit_sha="",
        status="queued",
        current_stage="queued",
    )
    db.add(task)
    db.commit()
    return task.id


class _RecordingExecutor:
    """Stands in for the seam; nothing reaches the host through it."""

    runtime = "docker"

    def __init__(self) -> None:
        self.calls: list[tuple[list[str], Path, int, bool]] = []

    def python_command(self, *args: str) -> list[str]:
        return ["python", *args]

    def run(
        self, command, cwd, timeout, *, writable: bool = False  # noqa: ANN001
    ) -> ExecutionResult:
        self.calls.append((list(command), Path(cwd), int(timeout), writable))
        return ExecutionResult(0, "1 passed", "", False, 0.01, list(command))


def _container_runtime_is_ready(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        preflight,
        "probe_container_sandbox",
        lambda config: ContainerProbe(True, "Docker runtime ready (image=test)."),
    )


def test_repository_tests_go_through_the_executor(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    recording = _RecordingExecutor()
    monkeypatch.setattr(repair_executor_module, "build_executor", lambda config: recording)
    _container_runtime_is_ready(monkeypatch)

    db = get_session()
    try:
        task_id = _seed_task(db, repo)
        config = AutoFixConfig()
        assert config.sandbox.runtime == "docker"

        result = execute_repair(db, task_id, PATCH, config=config)
    finally:
        db.close()

    assert result["checks"]["unit_tests"] == "passed"
    # The repository suite is the first thing that runs through the seam...
    command, cwd, _timeout, writable = recording.calls[0]
    # Hardened collection settings: the suite that grades the patch is the
    # repository's own, so addopts/python_files/... are overridden and the test
    # directory is named explicitly.
    assert command == [
        "python",
        "-m",
        "pytest",
        "-q",
        "-o",
        "addopts=",
        "-o",
        "python_files=test_*.py *_test.py",
        "-o",
        "python_classes=Test*",
        "-o",
        "python_functions=test*",
        "tests",
    ]
    assert cwd.name.startswith("repair-")
    assert writable is True
    # ... and the scanner rescan of the patched worktree runs through the same
    # seam too: the operator's scanner tools are not host subprocesses any
    # more, so they must not appear as one either.
    scanner_calls = [call[0] for call in recording.calls[1:]]
    assert scanner_calls, "the originating-scanner rescan must use the executor"


def test_executor_is_built_from_the_resolved_runtime(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No config argument still resolves one, and it drives the executor choice."""
    seen: dict[str, Any] = {}

    def _fake_build(config: AutoFixConfig) -> Any:
        seen["runtime"] = config.sandbox.runtime
        return _RecordingExecutor()

    monkeypatch.setattr(repair_executor_module, "build_executor", _fake_build)
    monkeypatch.setenv("AUTOFIX_SANDBOX_RUNTIME", "process")

    db = get_session()
    try:
        task_id = _seed_task(db, repo)
        result = execute_repair(db, task_id, PATCH)
    finally:
        db.close()

    assert seen["runtime"] == "process"
    assert result["checks"]["unit_tests"] == "passed"


def test_unusable_container_runtime_refuses_before_any_side_effect(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fail closed exactly like the verification engine: no silent host fallback."""
    monkeypatch.setattr(
        preflight,
        "probe_container_sandbox",
        lambda config: ContainerProbe(False, "The Docker daemon is not responding."),
    )
    monkeypatch.setattr(
        repair_executor_module, "build_executor", lambda config: _host_must_not_be_used()
    )

    db = get_session()
    try:
        task_id = _seed_task(db, repo)
        with pytest.raises(SandboxError, match="not usable"):
            execute_repair(db, task_id, PATCH)
    finally:
        db.close()

    worktrees = Path(__import__("tempfile").gettempdir()) / "autofix-worktrees" / f"repair-{task_id}"
    assert not worktrees.exists()


def _host_must_not_be_used() -> Any:
    raise AssertionError("the executor must not be built when the preflight refuses")


def test_module_has_no_host_test_runner() -> None:
    source = inspect.getsource(repair_executor_module)
    assert "build_executor" in source
    assert "require_repair_sandbox" in source
    # The host-runner helper from the verification gate must not be used here.
    assert "run_command_check" not in source
