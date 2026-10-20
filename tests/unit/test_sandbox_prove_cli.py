"""``autofix sandbox build|prove``: the container path must be provable on demand.

Without a Docker daemon these commands cannot prove anything, and the honest
outcome is a named failure with the sandbox exit code (9) - never a silent
success, and never a fallback that pretends the container ran.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from autofix_os.cli.main import app as APP
from autofix_os.sandbox.container_broker import ContainerSandboxBroker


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
