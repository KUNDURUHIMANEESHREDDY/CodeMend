"""H4 regression: a scanner child gets an allowlisted env, not the operator's.

Before this fix ``run_command`` deleted only names containing TOKEN/SECRET/
PASSWORD/KEY/CREDENTIAL, so ``AWS_PROFILE``, ``SSH_AUTH_SOCK``,
``GIT_SSH_COMMAND`` and ``KUBECONFIG`` reached every scanner subprocess
(reports/audit-security.md H4).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import cast

import pytest

from autofix_os.scanners.broker import run_command
from autofix_os.security.env import ENV_ALLOWLIST, ENV_FORCED

LEAKY_NAMES = (
    "AWS_PROFILE",
    "SSH_AUTH_SOCK",
    "GIT_SSH_COMMAND",
    "KUBECONFIG",
    "MY_SECRET_TOKEN",
)

_DUMP_ENV = "import json, os; print(json.dumps(dict(os.environ)))"


def _child_env(tmp_path: Path, env_overrides: dict[str, str] | None = None) -> dict[str, str]:
    result = run_command(
        [sys.executable, "-c", _DUMP_ENV],
        cwd=tmp_path,
        timeout=60,
        env_overrides=env_overrides,
    )
    assert result.exit_code == 0, result.stderr
    return cast("dict[str, str]", json.loads(result.stdout))


def _os_injected_names() -> set[str]:
    """Names the operating system adds to a child process on its own.

    macOS sets ``__CF_USER_TEXT_ENCODING`` in the environment of every
    process it creates, so the child sees a name that was never in the
    parent's environment and was never allowlisted. A child is launched
    with a minimal environment here; whatever appears beyond it was added
    by the OS.
    """
    result = subprocess.run(
        [sys.executable, "-c", _DUMP_ENV],
        env={"PATH": os.environ.get("PATH", "")},
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    return set(json.loads(result.stdout)) - {"PATH"}


def test_child_sees_only_allowlisted_vars(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in LEAKY_NAMES:
        monkeypatch.setenv(name, f"leak-{name}")

    child = _child_env(tmp_path)

    assert set(child) <= set(ENV_ALLOWLIST) | set(ENV_FORCED) | _os_injected_names()
    for name in LEAKY_NAMES:
        assert name not in child, f"{name} reached the scanner child"
    assert "PATH" in child, "PATH must survive on Windows or every tool breaks"


def test_env_overrides_win_after_the_allowlist(tmp_path: Path) -> None:
    child = _child_env(tmp_path, {"AFX_TEST_FLAG": "explicit", "NO_PROXY": "corp.example"})
    assert child["AFX_TEST_FLAG"] == "explicit"
    assert child["NO_PROXY"] == "corp.example"


def test_python_module_tool_still_runs(tmp_path: Path) -> None:
    result = run_command([sys.executable, "-m", "ruff", "--version"], cwd=tmp_path, timeout=120)
    assert result.exit_code == 0, result.stderr
    assert "ruff" in result.stdout.lower()


@pytest.mark.skipif(shutil.which("ruff") is None, reason="ruff launcher is not on PATH")
def test_ruff_launcher_still_resolves_through_the_scrubbed_path(tmp_path: Path) -> None:
    result = run_command(["ruff", "--version"], cwd=tmp_path, timeout=120)
    assert result.exit_code == 0, result.stderr
    assert "ruff" in result.stdout.lower()


@pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")
def test_git_still_resolves_through_the_scrubbed_path(tmp_path: Path) -> None:
    result = run_command(["git", "--version"], cwd=tmp_path, timeout=60)
    assert result.exit_code == 0, result.stderr
    assert result.stdout.startswith("git version")
