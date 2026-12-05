"""A timed-out container must be stopped, not just its Docker client.

``subprocess.run(timeout=...)`` kills the ``docker`` client process only; the
container keeps running (and keeps the worktree mounted) unless it is removed
by name. The broker therefore names every container and force-removes it on
timeout.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

from autofix_os.sandbox.container_broker import ContainerSandboxBroker


def _name_from(cmd: list[str]) -> str:
    return cmd[cmd.index("--name") + 1]


def test_a_timed_out_run_force_removes_the_container(tmp_path: Path, monkeypatch) -> None:
    calls: list[list[str]] = []

    def fake_run(cmd, **kwargs):  # noqa: ANN001, ANN202
        calls.append(list(cmd))
        if len(calls) == 1:
            raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout") or 1)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("autofix_os.sandbox.container_broker.subprocess.run", fake_run)
    broker = ContainerSandboxBroker(image="autofix-sandbox:test")

    result = broker.run_command(["python", "-c", "print(1)"], cwd=tmp_path, timeout=5)

    assert result.timed_out is True
    name = _name_from(calls[0])
    assert name.startswith("autofix-run-")
    assert calls[-1][1:] == ["rm", "-f", name]
