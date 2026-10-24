"""The prefetch resolves in a disposable container, not on the host.

The host used to fetch the dependencies itself: it had the network, it ran
pip, and the operator's machine carried whatever pip did. Now the resolution
runs inside a disposable container -- the operator's index, a scrubbed
environment, no host filesystem except the wheelhouse, the usual
non-root/read-only/dropped-caps/no-new-privileges/resource limits, a bounded
lifetime -- and the host only orchestrates.

The host path survives only as an explicit opt-in (off by default), and when
it is taken the result and the manifest say so. If no runtime is usable and
the host path is off, the prefetch refuses with a named error: it never
silently resolves on the host.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from autofix_os.sandbox.prefetch import (
    CONTAINER_WHEELHOUSE,
    PrefetchError,
    prefetch_dependencies,
    prefetch_policy,
)


class _FakeBroker:
    """A container broker that records what it was asked to run."""

    def __init__(
        self,
        *,
        ready: bool = True,
        reason: str = "",
        returncode: int = 0,
        output: str = "",
    ) -> None:
        self.ready = ready
        self.reason = reason
        self.returncode = returncode
        self.output = output
        self.built: list[dict[str, Any]] = []
        self.commands: list[list[str]] = []

    def runtime_ready(self) -> tuple[bool, str]:
        return (self.ready, self.reason)

    def build_docker_command(
        self,
        command: list[str],
        cwd: Path,
        env_overrides: dict[str, str],
        writable: bool = False,
        mounts: list[tuple[str, str, str]] | None = None,
        policy: Any = None,
        image: str | None = None,
    ) -> list[str]:
        self.built.append(
            {
                "command": list(command),
                "cwd": Path(cwd),
                "env": dict(env_overrides or {}),
                "writable": writable,
                "mounts": list(mounts or []),
                "policy": policy,
                "image": image,
            }
        )
        return ["docker", "run", *command]

    def run_captured(self, cmd: list[str], timeout: int = 60) -> tuple[int, str]:
        self.commands.append(list(cmd))
        if self.returncode == 0 and self.built:
            # The resolver produced wheels in the mounted wheelhouse.
            for source, _dst, _mode in self.built[-1]["mounts"]:
                dest = Path(source)
                dest.mkdir(parents=True, exist_ok=True)
                (dest / "pytest-8.0.0-py3-none-any.whl").write_bytes(b"wheel")
        return (self.returncode, self.output)


class _RecordingHostRunner:
    """The host resolver: it must only be used when it is explicitly allowed."""

    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def __call__(self, argv: Any, cwd: Path, env: dict[str, str]) -> Any:
        from autofix_os.scanners.broker import ExecutionResult

        args = [str(part) for part in argv]
        self.calls.append(args)
        # The host resolver produced wheels in the wheelhouse too.
        dest = Path(args[args.index("--dest") + 1])
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "pytest-8.0.0-py3-none-any.whl").write_bytes(b"wheel")
        return ExecutionResult(
            exit_code=0,
            stdout="",
            stderr="",
            timed_out=False,
            duration_seconds=0.01,
            command=[str(part) for part in argv],
        )


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "requirements.txt").write_text("pytest==8.0.0\n", encoding="utf-8")
    return repo


def _resolve(repo: Path, wheelhouse: Path, broker: _FakeBroker, **kwargs: Any) -> Any:
    options: dict[str, Any] = {
        "platform": "manylinux_2_17_x86_64",
        "python_version": "3.11",
        "broker": broker,
        "policy": None,
        "image": "autofix-sandbox:scanner-tools",
        "network": "enabled",
    }
    options.update(kwargs)
    return prefetch_dependencies(repo, wheelhouse, **options)


def test_the_resolution_runs_in_the_container_not_on_the_host(tmp_path: Path) -> None:
    """The resolver argv is the container's, and the host is never asked."""
    repo = _repo(tmp_path)
    broker = _FakeBroker()
    host = _RecordingHostRunner()

    _resolve(repo, tmp_path / "wheelhouse", broker, runner=host)

    assert host.calls == [], "the host must not resolve anything"
    assert len(broker.built) == 1
    built = broker.built[0]
    argv = built["command"]
    assert argv[:4] == ["python", "-m", "pip", "download"]
    assert "--only-binary=:all:" in argv
    assert "--dest" in argv
    assert argv[argv.index("--dest") + 1] == CONTAINER_WHEELHOUSE
    assert "pytest==8.0.0" in argv
    # The repository is not mounted: only the wheelhouse is.
    assert built["cwd"] != repo
    assert [mount for mount in built["mounts"] if str(repo) in mount[0]] == []
    assert (str(tmp_path / "wheelhouse"), CONTAINER_WHEELHOUSE, "rw") in [
        (m[0], m[1], m[2]) for m in built["mounts"]
    ]


def test_the_container_gets_a_scrubbed_environment(tmp_path: Path) -> None:
    """No PIP_* configuration, no tokens, no cloud keys, no SSH agent."""
    repo = _repo(tmp_path)
    broker = _FakeBroker()

    _resolve(
        repo, tmp_path / "wheelhouse", broker, index_url="https://pypi.example/simple"
    )

    env = broker.built[0]["env"]
    assert env.get("PIP_INDEX_URL") == "https://pypi.example/simple"
    assert "PIP_CONFIG_FILE" not in env
    assert "PIP_EXTRA_INDEX_URL" not in env
    for key in env:
        assert "TOKEN" not in key.upper()
        assert "SECRET" not in key.upper()
        assert "AWS" not in key.upper()
        assert "SSH" not in key.upper()
        assert "KEY" not in key.upper()


def test_the_container_policy_is_the_usual_one() -> None:
    """Non-root, read-only root, dropped capabilities, limits, no-new-privileges."""
    policy = prefetch_policy("enabled")
    assert policy.network_mode == "bridge"
    assert policy.read_only_root is True
    assert policy.user == "1000:1000"
    assert policy.cap_drop == ["ALL"]
    assert "no-new-privileges:true" in policy.security_opt
    assert policy.memory_limit
    assert policy.pids_limit > 0
    # "disabled" is the only posture with no egress at all, and the prefetch
    # refuses under it rather than resolving nothing.
    with pytest.raises(PrefetchError):
        prefetch_policy("disabled")


def test_the_refusal_names_the_missing_precondition(tmp_path: Path) -> None:
    """No runtime and no host opt-in: a named refusal, not a host resolution."""
    repo = _repo(tmp_path)
    broker = _FakeBroker(ready=False, reason="The Docker daemon is not responding.")
    host = _RecordingHostRunner()

    with pytest.raises(PrefetchError) as excinfo:
        _resolve(repo, tmp_path / "wheelhouse", broker, runner=host)

    message = str(excinfo.value)
    assert "Docker daemon" in message
    assert "prefetch_on_host" in message
    assert host.calls == []


def test_the_host_path_is_only_taken_when_explicitly_allowed(tmp_path: Path) -> None:
    """The operator opted in, so the host resolves -- and the result says so."""
    repo = _repo(tmp_path)
    broker = _FakeBroker(ready=False, reason="The Docker daemon is not responding.")
    host = _RecordingHostRunner()

    result = _resolve(
        repo,
        tmp_path / "wheelhouse",
        broker,
        runner=host,
        allow_host=True,
    )

    assert host.calls, "the host path was explicitly allowed"
    assert result.resolved_on == "host"
    manifest = json.loads(
        (tmp_path / "wheelhouse" / result.manifest_name).read_text(encoding="utf-8")
    )
    assert manifest["resolved_on"] == "host"


def test_the_manifest_names_the_index_the_wheels_came_from(tmp_path: Path) -> None:
    """The provenance of a wheel is "this index, over TLS, at this time"."""
    repo = _repo(tmp_path)
    broker = _FakeBroker()

    result = _resolve(
        repo,
        tmp_path / "wheelhouse",
        broker,
        index_url="https://pypi.example/simple",
    )

    manifest = json.loads(
        (tmp_path / "wheelhouse" / result.manifest_name).read_text(encoding="utf-8")
    )
    assert manifest["index_url"] == "https://pypi.example/simple"
    assert manifest["index_host"] == "pypi.example"
    assert manifest["resolved_at"]
    # The lock carries the same provenance.
    lock = (tmp_path / "wheelhouse" / result.lock_name).read_text(encoding="utf-8")
    assert "pypi.example" in lock


def test_a_container_resolution_names_itself(tmp_path: Path) -> None:
    """A container resolution says so in the result and the manifest."""
    repo = _repo(tmp_path)
    broker = _FakeBroker()

    result = _resolve(repo, tmp_path / "wheelhouse", broker)

    assert result.resolved_on == "container"
    manifest = json.loads(
        (tmp_path / "wheelhouse" / result.manifest_name).read_text(encoding="utf-8")
    )
    assert manifest["resolved_on"] == "container"
