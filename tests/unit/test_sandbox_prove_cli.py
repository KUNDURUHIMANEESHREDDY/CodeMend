"""``autofix sandbox build|prove``: the container path must be provable on demand.

Without a Docker daemon these commands cannot prove anything, and the honest
outcome is a named failure with the sandbox exit code (9) - never a silent
success, and never a fallback that pretends the container ran.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from autofix_os.cli import commands as cli_commands
from autofix_os.cli.main import app as APP
from autofix_os.config.schema import AutoFixConfig
from autofix_os.domain.errors import SandboxError
from autofix_os.sandbox import prove as prove_module
from autofix_os.sandbox.container_broker import ContainerSandboxBroker, ExecutionResult
from autofix_os.sandbox.prefetch import PrefetchError


@pytest.fixture()
def cli_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Throwaway data/config dirs plus a tiny repository with a test suite."""
    data_dir = tmp_path / "data"
    config_dir = tmp_path / "config"
    repo = tmp_path / "repo"
    for directory in (data_dir, config_dir, repo):
        directory.mkdir()
    (repo / "tests").mkdir()
    (repo / "tests" / "test_sample.py").write_text(
        "def test_ok():\n    assert True\n", encoding="utf-8"
    )
    monkeypatch.setenv("AUTOFIX_DATA_DIR", str(data_dir))
    monkeypatch.setenv("AUTOFIX_CONFIG_DIR", str(config_dir))
    return repo


@pytest.fixture()
def no_docker_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    """No docker CLI and no daemon: the runtime cannot be honoured."""
    monkeypatch.setattr(ContainerSandboxBroker, "binary_available", lambda self: False)
    monkeypatch.setattr(ContainerSandboxBroker, "is_available", lambda self: False)


def test_the_sandbox_group_is_registered() -> None:
    result = CliRunner().invoke(APP, ["sandbox", "--help"])

    assert result.exit_code == 0, result.output
    assert "build" in result.output
    assert "prove" in result.output


def test_sandbox_build_fails_with_the_sandbox_exit_code_without_a_runtime(
    cli_env: Path, no_docker_runtime: None
) -> None:
    result = CliRunner().invoke(APP, ["sandbox", "build"])

    assert result.exit_code == 9, result.output
    assert "docker" in result.output.lower()


def test_sandbox_prove_fails_with_the_sandbox_exit_code_without_a_runtime(
    cli_env: Path, no_docker_runtime: None
) -> None:
    result = CliRunner().invoke(APP, ["sandbox", "prove", "--repo", str(cli_env)])

    assert result.exit_code == 9, result.output
    assert "docker" in result.output.lower()
    # A failed proof must never read as a successful one.
    assert "proven" not in result.output.lower()


def test_sandbox_prove_refuses_a_protected_path(
    cli_env: Path, no_docker_runtime: None
) -> None:
    """The repository under test is the trust boundary, like a scan target."""
    result = CliRunner().invoke(APP, ["sandbox", "prove", "--repo", str(Path.home())])

    assert result.exit_code == 2, result.output
    assert "refus" in result.output.lower()


def _fake_executor(monkeypatch: pytest.MonkeyPatch, exit_code: int, stdout: str = "") -> None:
    """Make the proof's executor answer with *exit_code*."""

    class _FakeExecutor:
        runtime = "docker"

        def python_command(self, *args: str) -> list[str]:
            return ["python", *args]

        def run(self, command, cwd, timeout, *, writable: bool = False):  # noqa: ANN001
            return ExecutionResult(
                exit_code=exit_code,
                stdout=stdout,
                stderr="",
                timed_out=False,
                duration_seconds=0.0,
                command=list(command),
            )

    monkeypatch.setattr(prove_module, "build_executor", lambda config: _FakeExecutor())
    monkeypatch.setattr(prove_module, "require_repair_sandbox", lambda config: "docker")


def test_a_passing_suite_is_proven(cli_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_executor(monkeypatch, 0)

    proof = prove_module.prove_sandbox(AutoFixConfig(), cli_env)

    assert proof.verdict == "proven"
    assert proof.proven is True


def test_a_failing_suite_is_reported_as_a_failing_suite(
    cli_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake_executor(monkeypatch, 1, stdout="1 failed, 0 passed")

    proof = prove_module.prove_sandbox(AutoFixConfig(), cli_env)

    assert proof.verdict == "suite_failed"
    assert "failed" in proof.detail.lower()
    assert "could not" not in proof.detail.lower()


@pytest.mark.parametrize("exit_code", [2, 3, 4, 5])
def test_the_codes_that_mean_the_suite_could_not_run(
    cli_env: Path, monkeypatch: pytest.MonkeyPatch, exit_code: int
) -> None:
    """A collection error is not a failing suite, and it is not a proof."""
    _fake_executor(
        monkeypatch, exit_code, stdout="ModuleNotFoundError: No module named 'sqlalchemy'"
    )

    proof = prove_module.prove_sandbox(AutoFixConfig(), cli_env)

    assert proof.verdict == "suite_could_not_run"
    assert "could not be collected" in proof.detail.lower()
    assert "dependencies" in proof.detail.lower()


def test_the_cli_reports_a_suite_that_could_not_run_as_a_check_failure(
    cli_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake_executor(monkeypatch, 2, stdout="ModuleNotFoundError: No module named 'x'")

    result = CliRunner().invoke(
        APP, ["--json", "sandbox", "prove", "--repo", str(cli_env)]
    )

    assert result.exit_code == 4, result.output
    payload = json.loads(result.stdout)
    assert payload["verdict"] == "suite_could_not_run"
    assert "could not be collected" in payload["detail"].lower()


def test_sandbox_prove_refuses_the_trusted_local_runtime(
    cli_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A proof of the *container* path cannot be given by host execution."""
    config_dir = cli_env.parent / "config"
    (config_dir / "config.toml").write_text(
        '[sandbox]\nruntime = "process"\n', encoding="utf-8"
    )

    result = CliRunner().invoke(APP, ["sandbox", "prove", "--repo", str(cli_env)])

    assert result.exit_code == 9, result.output
    assert "process" in result.output.lower()


def test_derived_image_failure_uses_structured_sandbox_error(
    cli_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail_build(*args, **kwargs):
        raise SandboxError("sandbox runtime unavailable")

    monkeypatch.setattr(cli_commands, "build_derived_image", fail_build)
    result = CliRunner().invoke(APP, ["--json", "sandbox", "build-image", str(cli_env)])

    assert result.exit_code == 9, result.output
    payload = json.loads(result.stdout)
    assert payload["status"] == "error"
    assert payload["exit_code"] == 9
    assert "sandbox runtime unavailable" in payload["error"]


def test_prefetch_failure_uses_structured_check_error(
    cli_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli_commands, "manifest_image", lambda: {})

    def fail_prefetch(*args, **kwargs):
        raise PrefetchError("prefetch resolver unavailable")

    monkeypatch.setattr(cli_commands, "prefetch_dependencies", fail_prefetch)
    result = CliRunner().invoke(
        APP, ["--json", "sandbox", "prefetch", "--repo", str(cli_env)]
    )

    assert result.exit_code == 4, result.output
    payload = json.loads(result.stdout)
    assert payload["status"] == "error"
    assert payload["exit_code"] == 4
    assert "prefetch resolver unavailable" in payload["error"]
