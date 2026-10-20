"""Captured subprocess output must survive a byte the locale cannot decode.

A child that writes a byte sequence invalid in the locale encoding (a docker
build log, a scanner report with a stray ``0x81``, a commit message in another
encoding) used to kill the reader thread: the exception never reached the
caller, the captured output was silently truncated, and the caller could act
on half the truth. The captured output is now decoded explicitly and
tolerantly, so one bad byte costs that byte and nothing else.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from autofix_os.repository import git_adapter
from autofix_os.scanners import broker

#: 0x81 and 0xff are invalid UTF-8 continuation bytes, and 0xff is undefined
#: in the Windows locale encoding (cp1252), so this sequence breaks a strict
#: decode on both.
BAD_BYTES = b"\x81\xff\n"

#: The readable part that must survive the bad byte.
READABLE = "readable line"

#: A child that writes the bad byte first and the readable line after it.
_CHILD = (
    r"import sys; "
    r"sys.stdout.buffer.write(b'\x81\xff\n'); "
    r"sys.stdout.buffer.write(b'readable line\n'); "
    r"sys.stdout.flush()"
)

#: The same child, but it fails: the exit code must still be reported.
_CHILD_FAILING = _CHILD + "; sys.exit(3)"


def _child(script: str) -> list[str]:
    return [sys.executable, "-c", script]


def _git(repo: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True
    )
    return completed.stdout


def _repo_with_an_undecodable_commit_message(tmp_path: Path) -> Path:
    """A repository whose latest commit message carries an undecodable byte."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "decoding@autofix.test")
    _git(repo, "config", "user.name", "Decoding")
    _git(repo, "config", "commit.gpgsign", "false")
    (repo / "app.py").write_text("x = 1\n", encoding="utf-8")
    _git(repo, "add", ".")
    message = repo / "message.txt"
    message.write_bytes(BAD_BYTES + READABLE.encode("utf-8") + b"\n")
    _git(repo, "commit", "-q", "-F", str(message))
    message.unlink()
    return repo


def test_the_scanner_broker_keeps_the_readable_output(tmp_path: Path) -> None:
    """One undecodable byte must not cost the output around it."""
    result = broker.run_command(_child(_CHILD), cwd=tmp_path, timeout=30)

    assert result.exit_code == 0
    assert READABLE in result.stdout


def test_the_scanner_broker_still_reports_a_failing_exit_code(tmp_path: Path) -> None:
    """A failing child is still a failing child after the bad byte."""
    result = broker.run_command(_child(_CHILD_FAILING), cwd=tmp_path, timeout=30)

    assert result.exit_code == 3
    assert READABLE in result.stdout


def test_the_git_adapter_keeps_the_readable_output(tmp_path: Path) -> None:
    """``git log`` output with an undecodable byte still reads."""
    repo = _repo_with_an_undecodable_commit_message(tmp_path)

    out = git_adapter._run(["log", "-1", "--format=%B"], cwd=repo)

    assert READABLE in out


def test_the_git_adapter_keeps_its_text_flag_working(tmp_path: Path) -> None:
    """The explicit ``text=False`` mode still returns the decoded output."""
    repo = _repo_with_an_undecodable_commit_message(tmp_path)

    out = git_adapter._run(["log", "-1", "--format=%B"], cwd=repo, text=False)

    assert READABLE in out


def test_the_patcher_still_reads_the_worktree(tmp_path: Path) -> None:
    """The patcher's own git calls keep working after the decoding fix."""
    from autofix_os.patching import patcher

    repo = _repo_with_an_undecodable_commit_message(tmp_path)
    (repo / "app.py").write_text("x = 2\n", encoding="utf-8")

    assert patcher.changed_files(repo) == ["app.py"]
    assert "x = 2" in patcher.generate_diff(repo, "HEAD")
