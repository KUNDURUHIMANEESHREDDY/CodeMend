"""Unit tests for SubprocessRunner, including the run_bytes seam.

Binary-safe command execution: raw bytes pass through without
``errors="replace"`` text decoding corrupting them.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from autofix_os.github.runner import RecordingCommandRunner, SubprocessRunner


def test_run_bytes_passes_binary_through_unchanged(tmp_path: Path) -> None:
    """run_bytes returns raw stdout bytes with no UTF-8 replacement."""
    runner = SubprocessRunner()
    result = runner.run_bytes(
        [sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'\\x00\\x01\\x02\\xff\\xfe\\xfd')"],
        cwd=tmp_path,
        timeout=30,
    )
    assert result.ok
    assert result.stdout_bytes == b"\x00\x01\x02\xff\xfe\xfd"


def test_run_bytes_records_call(tmp_path: Path) -> None:
    """run_bytes records the invocation like run does."""
    runner = RecordingCommandRunner()
    runner.run_bytes(
        [sys.executable, "-c", "print('hello')"],
        cwd=tmp_path,
        timeout=30,
    )
    assert len(runner.calls) == 1
    assert runner.calls[0].argv[0] == sys.executable
