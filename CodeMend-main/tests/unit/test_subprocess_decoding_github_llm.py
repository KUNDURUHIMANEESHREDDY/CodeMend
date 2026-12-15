"""Subprocess output must be decoded explicitly, never with the locale encoding.

A child that emits a byte the locale cannot decode (a ``gh`` message, a git
remote URL, a model CLI banner) used to raise ``UnicodeDecodeError`` inside
the reader thread: the exception never reached the caller, the captured
output was silently truncated -- on this host it was lost entirely -- and the
caller acted on half a message. For ``gh auth status`` that meant reporting a
wrong auth state; for the opencode provider it meant parsing a model answer
out of a truncated body.

These tests run a *real* child that emits such a byte and check that the
parent does not crash, that the readable part survives in the captured
output, and that the exit code is still reported.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

from autofix_os.application.github_service import GitHubService
from autofix_os.config.schema import AutoFixConfig
from autofix_os.llm.llm import ProviderUnavailableError
from autofix_os.llm.opencode import OpenCodeCLIProvider

#: Bytes that cp1252 (the locale encoding on a Windows host) cannot decode.
UNDECODABLE = bytes([0x81, 0xFF])

#: An environment variable the child must never see.
SECRET_ENV_VAR = "OPENAI_API_KEY"


def _fake_tool(tmp_path: Path, name: str, stdout: bytes, exit_code: int) -> Path:
    """A fake CLI that writes *stdout* and exits with *exit_code*.

    It also reports what it saw of ``OPENAI_API_KEY``, so a test can prove
    the child environment allowlist still applies.
    """
    child = tmp_path / f"{name}_child.py"
    child.write_text(
        "import os, sys\n"
        f"sys.stdout.buffer.write({stdout!r})\n"
        "sys.stdout.write('ENV-OPENAI_API_KEY=' + os.environ.get('OPENAI_API_KEY', '<absent>') + '\\n')\n"
        "sys.stdout.flush()\n"
        "sys.stderr.write('ERR-LINE\\n')\n"
        f"sys.exit({exit_code})\n",
        encoding="utf-8",
    )
    if sys.platform == "win32":
        tool = tmp_path / f"{name}.cmd"
        tool.write_text(f'@echo off\r\n"{sys.executable}" "{child}" %*\r\n', encoding="utf-8")
    else:
        tool = tmp_path / name
        tool.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{child}" "$@"\n', encoding="utf-8")
        tool.chmod(0o755)
    return tool


def test_the_gh_auth_probe_keeps_the_readable_output(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``gh auth status`` must not report a wrong auth state because of one byte."""
    tool = _fake_tool(
        tmp_path,
        "gh",
        UNDECODABLE + b"\nLogged in to github.com account octocat\n",
        0,
    )
    monkeypatch.setattr(shutil, "which", lambda name: str(tool) if name == "gh" else None)

    service = GitHubService(AutoFixConfig(), tmp_path / "data")
    status = service.get_auth_status()

    # The exit code is still reported...
    assert status.is_authenticated is True
    # ...and the readable part of the answer survived the undecodable byte.
    assert status.account == "octocat"
    assert "octocat" in status.raw_message


def test_the_gh_auth_probe_reports_a_failed_login(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A non-zero exit code is still a failed login, whatever the output said."""
    tool = _fake_tool(
        tmp_path,
        "gh",
        UNDECODABLE + b"\nYou are not logged into any GitHub hosts\n",
        1,
    )
    monkeypatch.setattr(shutil, "which", lambda name: str(tool) if name == "gh" else None)

    service = GitHubService(AutoFixConfig(), tmp_path / "data")
    status = service.get_auth_status()

    assert status.is_authenticated is False
    assert "not logged into" in status.raw_message


def test_the_opencode_invocation_keeps_the_readable_output(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The model answer must survive a byte the locale cannot decode."""
    monkeypatch.setenv(SECRET_ENV_VAR, "leak-openai")
    tool = _fake_tool(tmp_path, "opencode", UNDECODABLE + b"\n" + b'{"ok": true}\n', 0)

    provider = OpenCodeCLIProvider(executable=str(tool), data_sharing_consent=True)
    parsed, stdout = provider._invoke("prompt", 30.0, max_tokens=100)

    # The readable part survived and was parsed.
    assert parsed == {"ok": True}
    # The child environment allowlist still applies: the credential never
    # reached the child, and the output never carried it.
    assert "ENV-OPENAI_API_KEY=<absent>" in stdout
    assert "leak-openai" not in stdout


def test_the_opencode_exit_code_is_still_reported(tmp_path: Path) -> None:
    """A failing CLI is still reported with its exit code."""
    tool = _fake_tool(tmp_path, "opencode", UNDECODABLE + b"\n", 7)

    provider = OpenCodeCLIProvider(executable=str(tool), data_sharing_consent=True)

    with pytest.raises(ProviderUnavailableError) as excinfo:
        provider._invoke("prompt", 30.0, max_tokens=100)

    assert "exited with code 7" in str(excinfo.value)
