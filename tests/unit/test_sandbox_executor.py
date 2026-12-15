"""The sandbox execution seam: repository code never runs through a bare subprocess.

These tests prove the *routing*, which is what makes ``sandbox.runtime`` an
enforceable control rather than a label: with ``runtime = "docker"`` the
verification engine hands repository commands to the container broker, and the
host runner is never reached.
"""

from __future__ import annotations

import ast
import inspect
from pathlib import Path
from types import SimpleNamespace

import pytest

import autofix_os
from autofix_os.application import repair_service
from autofix_os.config.schema import AutoFixConfig
from autofix_os.domain.errors import SandboxError
from autofix_os.domain.exit_codes import ExitCode
from autofix_os.sandbox.container_broker import ContainerSandboxBroker
from autofix_os.sandbox.executor import (
    ContainerExecutor,
    ProcessExecutor,
    build_executor,
    container_policy,
)
from autofix_os.scanners.broker import ExecutionResult
from autofix_os.security.path_safety import PathSafetyError

# ---------------------------------------------------------------------------
# The seam
# ---------------------------------------------------------------------------


class _RecordingBroker:
    def __init__(self) -> None:
        self.calls: list[tuple[list[str], Path, int, bool]] = []

    def run_command(
        self,
        command: list[str],
        cwd: Path,
        timeout: int | None = None,
        writable: bool = False,
        **kwargs: object,
    ) -> ExecutionResult:
        self.calls.append((list(command), Path(cwd), int(timeout or 0), writable))
        return ExecutionResult(
            exit_code=0,
            stdout="ok",
            stderr="",
            timed_out=False,
            duration_seconds=0.0,
            command=list(command),
        )


def test_build_executor_selects_by_runtime() -> None:
    config = AutoFixConfig()
    assert isinstance(build_executor(config), ContainerExecutor)
    config.sandbox.runtime = "process"
    assert isinstance(build_executor(config), ProcessExecutor)


def test_python_command_is_runtime_specific() -> None:
    assert ContainerExecutor(_RecordingBroker()).python_command("-m", "pytest") == [
        "python",
        "-m",
        "pytest",
    ]
    host = ProcessExecutor().python_command("-m", "pytest")
    assert host[1:] == ["-m", "pytest"]
    assert Path(host[0]).is_absolute()


def test_container_executor_forwards_command_cwd_writable_and_timeout(tmp_path: Path) -> None:
    broker = _RecordingBroker()
    executor = ContainerExecutor(broker)  # type: ignore[arg-type]
    executor.run(["python", "-m", "pytest", "-q"], tmp_path, 60, writable=True)
    assert broker.calls == [(["python", "-m", "pytest", "-q"], tmp_path, 60, True)]


def test_the_judging_policy_is_network_denied_whatever_the_config_says() -> None:
    """The judging run executes repository code: it never gets egress.

    The one run that may reach the network is the prefetch's resolution
    container, and it has its own policy. A configuration that asks for
    network access in the judging run is not honoured -- the run is
    network-denied either way.
    """
    config = AutoFixConfig()
    config.sandbox.deny_network = False
    config.sandbox.read_only_root = False
    config.sandbox.drop_capabilities = ["NET_RAW"]
    policy = container_policy(config)
    assert policy.network_mode == "none"
    assert policy.read_only_root is False
    assert policy.cap_drop == ["NET_RAW"]
    assert container_policy(AutoFixConfig()).network_mode == "none"


def test_the_configured_resource_limits_reach_the_container_policy() -> None:
    """The operator's memory/CPU/PID limits must not be decoration."""
    config = AutoFixConfig()
    config.sandbox.memory_limit_mb = 256
    config.sandbox.cpu_limit = 3
    config.sandbox.process_limit = 64

    policy = container_policy(config)

    assert policy.memory_limit == "256m"
    assert policy.cpu_limit == "3"
    assert policy.pids_limit == 64


# ---------------------------------------------------------------------------
# The engine and the repair service actually use the seam
# ---------------------------------------------------------------------------


def test_engine_runs_repository_tests_through_the_executor(monkeypatch, tmp_path: Path) -> None:
    from autofix_os.verification import engine as engine_module

    worktree = tmp_path / "worktree"
    (worktree / "tests").mkdir(parents=True)
    seen: dict[str, object] = {}

    class _Executor:
        runtime = "docker"

        def python_command(self, *args: str) -> list[str]:
            seen["argv"] = list(args)
            return ["python", *args]

        def run(
            self, command, cwd, timeout, *, writable: bool = False  # noqa: ANN001
        ) -> ExecutionResult:
            seen["run"] = (list(command), Path(cwd), writable)
            # The engine classifies the run from the JUnit report the judging
            # argv asks for, so the fake run writes a passing one: a run whose
            # per-test outcomes cannot be read proves nothing.
            (Path(cwd) / ".autofix-pytest.xml").write_text(
                '<?xml version="1.0" encoding="utf-8"?>\n'
                '<testsuites><testsuite name="pytest" tests="1" errors="0" '
                'failures="0" skipped="0">'
                '<testcase classname="test_mod" name="test_greet" '
                'file="tests/test_mod.py" time="0.0" />'
                "</testsuite></testsuites>\n",
                encoding="utf-8",
            )
            return ExecutionResult(0, "1 passed", "", False, 0.01, list(command))

    def _host_runner(*args: object, **kwargs: object) -> ExecutionResult:
        raise AssertionError("repository tests must not run through the host runner")

    monkeypatch.setattr(engine_module, "build_executor", lambda config: _Executor())
    monkeypatch.setattr(engine_module, "run_command", _host_runner)

    engine = engine_module.VerificationEngine(
        AutoFixConfig(), tmp_path / "artifacts", tmp_path / "worktrees"
    )
    check = engine._tests(worktree, SimpleNamespace(category="code_quality", id="f1"))

    assert check.status == "passed"
    # The repository's pytest config is untrusted input: addopts, python_files,
    # python_classes and python_functions are overridden so a patch cannot
    # neuter the suite that grades it, and the test directory is named
    # explicitly so `testpaths` cannot redirect the run.
    expected = [
        "-P",
        "-m",
        "pytest",
        "-q",
        # Machine-readable per-test outcomes for the baseline comparison; no
        # repository pytest configuration can remove it (addopts is overridden).
        "--junit-xml=.autofix-pytest.xml",
        "-p",
        "no:cacheprovider",
        "-o",
        "addopts=",
        "-o",
        "python_files=test_*.py *_test.py",
        "-o",
        "python_classes=Test*",
        "-o",
        "python_functions=test*",
        "-o",
        "junit_family=legacy",
        "-o",
        "pythonpath=.",
        f"--rootdir={worktree}",
        "tests",
    ]
    assert seen["argv"] == expected
    assert seen["run"] == (["python", *expected], worktree, True)
    assert "runtime=docker" in str(check.command)


def test_engine_syntax_check_uses_relative_paths_in_the_container(
    monkeypatch, tmp_path: Path
) -> None:
    from autofix_os.verification import engine as engine_module

    worktree = tmp_path / "worktree"
    (worktree / "app").mkdir(parents=True)
    (worktree / "app" / "mod.py").write_text("x = 1\n", encoding="utf-8")
    seen: dict[str, object] = {}

    class _Executor:
        runtime = "docker"

        def python_command(self, *args: str) -> list[str]:
            return ["python", *args]

        def run(self, command, cwd, timeout, *, writable: bool = False) -> ExecutionResult:  # noqa: ANN001
            seen["command"] = list(command)
            return ExecutionResult(0, "", "", False, 0.0, list(command))

    monkeypatch.setattr(engine_module, "build_executor", lambda config: _Executor())
    engine = engine_module.VerificationEngine(
        AutoFixConfig(), tmp_path / "artifacts", tmp_path / "worktrees"
    )
    check = engine._syntax(worktree, ["app/mod.py"])

    assert check is not None and check.status == "passed"
    assert seen["command"] == ["python", "-m", "py_compile", "app/mod.py"]


def test_repair_service_has_no_bare_subprocess_ruff_call() -> None:
    """Patch generation must go through the seam, not the operator's host env."""
    source = inspect.getsource(repair_service)
    assert "import subprocess" not in source
    assert "subprocess.run" not in source
    assert "build_executor" in source


# ---------------------------------------------------------------------------
# Container broker hardening (mounts, env)
# ---------------------------------------------------------------------------


def test_docker_socket_and_named_pipe_mounts_are_rejected(tmp_path: Path) -> None:
    broker = ContainerSandboxBroker()
    with pytest.raises(PathSafetyError):
        broker.build_docker_command(
            command=["ls"],
            cwd=tmp_path,
            env_overrides={},
            mounts=[("//./pipe/docker_engine", "/var/run/docker.sock", "ro")],
        )
    with pytest.raises(PathSafetyError):
        broker.build_docker_command(
            command=["ls"],
            cwd=tmp_path,
            env_overrides={},
            mounts=[("/var/run/docker.sock", "/var/run/docker.sock", "ro")],
        )
    socket = tmp_path / "docker.sock"
    socket.touch()
    with pytest.raises(PathSafetyError):
        broker._validate_mount(str(socket))


def test_env_overrides_are_scrubbed_like_the_host_environment(tmp_path: Path) -> None:
    broker = ContainerSandboxBroker()
    cmd = broker.build_docker_command(
        command=["echo", "1"],
        cwd=tmp_path,
        env_overrides={"MY_SERVICE_TOKEN": "leak", "BENIGN": "visible"},
    )
    joined = " ".join(cmd)
    assert "MY_SERVICE_TOKEN" not in joined
    assert "leak" not in joined
    assert "BENIGN=visible" in joined


def test_image_presence_probe_reports_false_without_a_daemon() -> None:
    broker = ContainerSandboxBroker(docker_bin="definitely-not-a-real-docker-binary")
    assert broker.image_present() is False


# ---------------------------------------------------------------------------
# G4: a refused sandbox is its own exit code, not an internal error
# ---------------------------------------------------------------------------


def test_sandbox_refusal_carries_the_sandbox_unavailable_exit_code(monkeypatch) -> None:
    from autofix_os.sandbox import preflight

    monkeypatch.setattr(
        preflight,
        "probe_container_sandbox",
        lambda config: preflight.ContainerProbe(False, "The Docker daemon is not responding."),
    )
    config = AutoFixConfig()
    assert config.sandbox.runtime == "docker"

    with pytest.raises(SandboxError) as excinfo:
        preflight.require_repair_sandbox(config)

    assert excinfo.value.exit_code == ExitCode.SANDBOX_OR_PERMISSION_UNAVAILABLE
    assert ExitCode.SANDBOX_OR_PERMISSION_UNAVAILABLE == 9


# ---------------------------------------------------------------------------
# G5: the host-subprocess allowlist (everything else must use the seam)
# ---------------------------------------------------------------------------

#: Files allowed to spawn a host process, and why. Any other module in src/ is a
#: regression: repository-controlled work must go through sandbox/executor.py.
HOST_SUBPROCESS_ALLOWLIST = {
    "autofix_os/scanners/broker.py",  # the host runner (process runtime)
    "autofix_os/sandbox/container_broker.py",  # the docker CLI itself
    "autofix_os/repository/git_adapter.py",  # host git plumbing (not repo code)
    "autofix_os/patching/patcher.py",  # host git plumbing (not repo code)
    "autofix_os/application/github_service.py",  # gh/git publishing tooling
    "autofix_os/github/runner.py",  # gh/git publishing tooling
    "autofix_os/cli/doctor.py",  # `--version` probes
    "autofix_os/llm/opencode.py",  # local CLI provider, scrubbed env
    "autofix_os/sandbox/prefetch.py",  # the host-side dependency resolution
    "autofix_os/github/cross_file_review.py",  # read-only git verify of a trusted checkout
    "autofix_os/review_local.py",  # read-only `git diff`/`git show` of the operator's own repo; no PR code is executed
    "autofix_os/github/isolated_behavior.py",  # Docker-only, pinned before/after behavior probe
}

_EXEC_ATTRS = {
    "run",
    "Popen",
    "call",
    "check_call",
    "check_output",
    "system",
    "popen",
    "spawnv",
    "spawnl",
    "create_subprocess_exec",
    "create_subprocess_shell",
}


def _host_exec_sites() -> set[str]:
    """Modules in src/ that call ``subprocess.*``/``os.system``-style APIs."""
    package = Path(autofix_os.__file__).parent
    sites: set[str] = set()
    for path in package.rglob("*.py"):
        # ``utf-8-sig`` strips a byte-order mark when the file has one: a BOM
        # is legal in a Python source file, so the scan must not stop at it.
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Attribute) or node.attr not in _EXEC_ATTRS:
                continue
            if isinstance(node.value, ast.Name) and node.value.id in {"subprocess", "os"}:
                sites.add(path.relative_to(package.parent).as_posix())
    return sites


def test_host_subprocess_sites_are_allowlisted() -> None:
    unexpected = _host_exec_sites() - HOST_SUBPROCESS_ALLOWLIST
    assert not unexpected, (
        "these modules spawn a host process outside sandbox/executor.py: "
        + ", ".join(sorted(unexpected))
    )


def test_a_slow_docker_daemon_is_still_honoured(monkeypatch) -> None:
    """A cold daemon answers slowly; the probe must wait for it.

    ``docker info`` took 39 seconds on the host where this was measured. The
    scan path is fail-closed, so a probe that gives up early turns a working
    runtime into an "unusable" one and refuses the scan with exit 9. The fake
    answers after eleven seconds - longer than the ten the probe used to
    allow - so it fails if the timeout is tightened again.
    """
    import subprocess
    import time

    from autofix_os.sandbox import container_broker as broker_module

    class _SlowProc:
        returncode = 0
        stdout = ""
        stderr = ""

    def fake_run(cmd, **kwargs):  # noqa: ANN001, ANN202
        # Behave like subprocess.run: a slow child that outruns the budget
        # raises TimeoutExpired, exactly as the real one does.
        budget = kwargs.get("timeout")
        started = time.monotonic()
        time.sleep(11)
        if budget is not None and time.monotonic() - started > budget:
            raise subprocess.TimeoutExpired(cmd, budget)
        return _SlowProc()

    monkeypatch.setattr(broker_module.subprocess, "run", fake_run)
    broker = broker_module.ContainerSandboxBroker(image="autofix-sandbox:test")

    assert broker.is_available() is True


def test_the_probe_timeouts_are_named_and_generous() -> None:
    from autofix_os.sandbox.container_broker import (
        IMAGE_PROBE_TIMEOUT_SECONDS,
        PROBE_TIMEOUT_SECONDS,
    )

    assert PROBE_TIMEOUT_SECONDS >= 60
    assert IMAGE_PROBE_TIMEOUT_SECONDS >= 30
