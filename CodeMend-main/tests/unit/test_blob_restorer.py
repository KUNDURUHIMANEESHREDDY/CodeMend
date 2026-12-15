"""Unit tests for BlobRestorer: byte-exact blob restoration from a Git repo.

The restorer returns raw blob bytes (no UTF-8 re-encode corruption),
preserving binary files, symlinks, and gitlinks correctly.
"""

from __future__ import annotations

import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from autofix_os.domain.errors import VerificationFailureError
from autofix_os.github.runner import RecordingCommandRunner, SubprocessRunner
from autofix_os.patching.blob_restorer import BlobRestorer


def _make_repo(root: Path) -> None:
    """Create a git repo with a text file and a binary file committed."""
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.email", "test@test"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "test"], cwd=root, check=True)
    (root / "text.txt").write_bytes(b"hello world\n")
    (root / "binary.bin").write_bytes(b"\x00\x01\x02\xff\xfe\xfd")
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "initial"], cwd=root, check=True)


class _CapturingRunner(SubprocessRunner):
    """SubprocessRunner that records the last argv it was given."""

    def __init__(self) -> None:
        super().__init__()
        self.last_argv: list[str] | None = None

    def run_bytes(
        self,
        argv: Sequence[str],
        *,
        cwd: Path | None = None,
        timeout: float = 60.0,
        input_bytes: bytes | None = None,
    ):
        self.last_argv = [str(part) for part in argv]
        return super().run_bytes(argv, cwd=cwd, timeout=timeout, input_bytes=input_bytes)


def test_restore_returns_text_blob_bytes(tmp_path: Path) -> None:
    _make_repo(tmp_path)
    restorer = BlobRestorer(SubprocessRunner())
    result = restorer.restore(tmp_path, ["text.txt"])
    assert result == {"text.txt": b"hello world\n"}


def test_restore_returns_binary_blob_bytes_unchanged(tmp_path: Path) -> None:
    _make_repo(tmp_path)
    restorer = BlobRestorer(SubprocessRunner())
    result = restorer.restore(tmp_path, ["binary.bin"])
    assert result == {"binary.bin": b"\x00\x01\x02\xff\xfe\xfd"}


def test_restore_uses_cat_file_plumbing(tmp_path: Path) -> None:
    _make_repo(tmp_path)
    runner = _CapturingRunner()
    restorer = BlobRestorer(runner)
    restorer.restore(tmp_path, ["text.txt"])
    assert runner.last_argv is not None
    assert runner.last_argv[:4] == ["git", "cat-file", "-p", "HEAD:text.txt"]


def test_restore_missing_path_raises(tmp_path: Path) -> None:
    _make_repo(tmp_path)
    restorer = BlobRestorer(SubprocessRunner())
    with pytest.raises(VerificationFailureError):
        restorer.restore(tmp_path, ["does-not-exist.txt"])


def test_restore_empty_paths_returns_empty_dict(tmp_path: Path) -> None:
    _make_repo(tmp_path)
    restorer = BlobRestorer(SubprocessRunner())
    result = restorer.restore(tmp_path, [])
    assert result == {}
