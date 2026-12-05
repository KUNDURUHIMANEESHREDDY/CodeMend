"""Unit tests for ContainerSandboxBroker."""

from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from autofix_os.sandbox.container_broker import (
    ContainerPolicy,
    ContainerSandboxBroker,
    DockerSandboxBroker,
    SandboxBroker,
    get_broker,
)
from autofix_os.security.path_safety import PathSafetyError


def test_container_policy_defaults():
    pol = ContainerPolicy()
    assert pol.network_mode == "none"
    assert pol.user == "1000:1000"
    assert pol.memory_limit == "512m"
    assert pol.cpu_limit == "1"
    assert pol.pids_limit == 256
    assert pol.read_only_root is True
    assert any(area.path == "/tmp" for area in pol.tmpfs)
    assert "ALL" in pol.cap_drop


def test_a_mount_of_the_home_directory_is_rejected():
    broker = ContainerSandboxBroker()
    with pytest.raises(PathSafetyError):
        broker._validate_mount(str(Path.home()))


def test_a_mount_of_a_filesystem_root_is_rejected():
    broker = ContainerSandboxBroker()
    with pytest.raises(PathSafetyError):
        broker._validate_mount(str(Path.home().anchor))


def test_a_worktree_below_home_is_allowed(tmp_path):
    broker = ContainerSandboxBroker()
    broker._validate_mount(str(tmp_path))


def test_build_docker_command_basic(tmp_path):
    broker = ContainerSandboxBroker(image="test-image:latest")
    cmd = broker.build_docker_command(
        command=["python", "-m", "pytest"],
        cwd=tmp_path,
        env_overrides={"FOO": "bar"},
    )
    assert "docker" in cmd[0]
    assert "run" in cmd
    assert "--rm" in cmd
    assert "--network" in cmd
    idx_net = cmd.index("--network")
    assert cmd[idx_net + 1] == "none"
    assert "--memory" in cmd
    assert "--cpus" in cmd
    assert "--pids-limit" in cmd
    assert "--user" in cmd
    assert "--read-only" in cmd
    assert "-v" in cmd
    assert "-w" in cmd
    assert "test-image:latest" in cmd
    assert cmd[-3:] == ["python", "-m", "pytest"]
    # A run must never pull: a missing image is a named failure, not a fetch.
    assert cmd[cmd.index("--pull") + 1] == "never"


def test_build_docker_command_writable_mode(tmp_path):
    broker = ContainerSandboxBroker()
    cmd = broker.build_docker_command(
        command=["ls"],
        cwd=tmp_path,
        env_overrides={},
        writable=True,
    )
    # verify mount string ends with :rw
    mount_args = [cmd[i + 1] for i, arg in enumerate(cmd) if arg == "-v"]
    assert any(m.endswith(":rw") for m in mount_args)


def test_build_docker_command_scrubs_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "super-secret-gh-token")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "aws-secret")
    monkeypatch.setenv("DATABASE_PASSWORD", "db-pass")
    monkeypatch.setenv("PUBLIC_VAR", "visible")

    broker = ContainerSandboxBroker()
    cmd = broker.build_docker_command(
        command=["echo", "1"],
        cwd=tmp_path,
        env_overrides={},
    )
    cmd_str = " ".join(cmd)
    assert "GITHUB_TOKEN" not in cmd_str
    assert "super-secret-gh-token" not in cmd_str
    assert "AWS_SECRET_ACCESS_KEY" not in cmd_str
    assert "DATABASE_PASSWORD" not in cmd_str


def test_forbidden_mount_rejected(tmp_path):
    broker = ContainerSandboxBroker()
    with pytest.raises(PathSafetyError):
        broker.build_docker_command(
            command=["ls"],
            cwd=tmp_path,
            env_overrides={},
            mounts=[("/var/run/docker.sock", "/var/run/docker.sock", "ro")],
        )

    with pytest.raises(PathSafetyError):
        broker.build_docker_command(
            command=["ls"],
            cwd=tmp_path,
            env_overrides={},
            mounts=[("/home/user/.ssh", "/root/.ssh", "ro")],
        )


def test_is_available_true():
    broker = ContainerSandboxBroker()
    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=0)
        assert broker.is_available() is True


def test_is_available_false():
    broker = ContainerSandboxBroker()
    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=1)
        assert broker.is_available() is False

    with patch("subprocess.run", side_effect=FileNotFoundError):
        assert broker.is_available() is False


def test_run_command_success(tmp_path):
    broker = ContainerSandboxBroker()

    def fake_run(_cmd, **kwargs):
        kwargs["stdout"].write(b"clean output\n")
        return MagicMock(returncode=0)

    with patch("subprocess.run", side_effect=fake_run):
        res = broker.run_command(["echo", "hi"], cwd=tmp_path)
        assert res.exit_code == 0
        assert "clean output" in res.stdout
        assert not res.timed_out


def test_run_command_timeout(tmp_path):
    broker = ContainerSandboxBroker()

    def fake_run(_cmd, **kwargs):
        kwargs["stdout"].write(b"partial")
        raise subprocess.TimeoutExpired(cmd="docker", timeout=5, output="partial")

    with patch("subprocess.run", side_effect=fake_run):
        res = broker.run_command(["sleep", "10"], cwd=tmp_path, timeout=5)
        assert res.timed_out is True
        assert res.exit_code == -1
        assert "partial" in res.stdout


def test_run_command_docker_not_found(tmp_path):
    broker = ContainerSandboxBroker(docker_bin="nonexistent-docker")
    with patch("subprocess.run", side_effect=FileNotFoundError("not found")):
        res = broker.run_command(["ls"], cwd=tmp_path)
        assert res.exit_code == 127
        assert "not found" in res.stderr


def test_run_command_truncates_large_output(tmp_path):
    broker = ContainerSandboxBroker()
    large_stdout = "x" * 2000

    def fake_run(_cmd, **kwargs):
        kwargs["stdout"].write(large_stdout.encode())
        return MagicMock(returncode=0)

    with patch("subprocess.run", side_effect=fake_run):
        res = broker.run_command(["cat"], cwd=tmp_path, max_output_bytes=100)
        assert len(res.stdout) <= 120
        assert "[TRUNCATED]" in res.stdout


def test_run_command_redacts_tokens_in_output(tmp_path):
    broker = ContainerSandboxBroker()

    def fake_run(_cmd, **kwargs):
        kwargs["stdout"].write(b"Found key api_key: ghp_123456789012345678901234 in file\n")
        return MagicMock(returncode=0)

    with patch("subprocess.run", side_effect=fake_run):
        res = broker.run_command(["scan"], cwd=tmp_path)
        assert "ghp_" not in res.stdout
        assert "[REDACTED]" in res.stdout


def test_aliases_and_helper():
    assert SandboxBroker is ContainerSandboxBroker
    assert DockerSandboxBroker is ContainerSandboxBroker
    broker = get_broker(image="custom:latest")
    assert broker.image == "custom:latest"
    assert hasattr(broker, "run")
    assert hasattr(broker, "execute")
    assert hasattr(broker, "run_in_container")
