"""Regression coverage for process-tree termination on output overflow."""

from __future__ import annotations

import os
import sys
import time

import pytest

from autofix_os.llm import opencode
from tests.unit.test_process_tree import (
    _force_kill,
    _pid_alive,
    _wait_until_gone,
)


@pytest.mark.skipif(os.name == "nt", reason="POSIX process-group assertion")
def test_output_cap_kills_descendant_holding_inherited_pipe() -> None:
    # The grandchild inherits the parent's stdout/stderr. Killing only the
    # direct CLI process leaves the reader blocked until the grandchild exits.
    child_code = "import time; time.sleep(6)"
    parent_code = (
        "import subprocess,sys,time;"
        "subprocess.Popen([sys.executable,'-c'," + repr(child_code) + "]);"
        "sys.stdout.write('x'*4096);sys.stdout.flush();time.sleep(6)"
    )
    started = time.monotonic()
    stdout, stderr, _returncode, exceeded = opencode._run_bounded(
        [sys.executable, "-c", parent_code],
        timeout=10,
        max_output_bytes=64,
        env={"PATH": os.environ.get("PATH", "")},
        cwd=str(opencode.SAFE_CWD),
    )

    assert exceeded is True
    assert len(stdout.encode("utf-8")) + len(stderr.encode("utf-8")) <= 64
    assert time.monotonic() - started < 4.5


@pytest.mark.skipif(os.name == "nt", reason="POSIX process-group assertion")
def test_successful_parent_exit_does_not_leave_descendant_holding_pipe() -> None:
    child_code = "import time; time.sleep(8)"
    parent_code = (
        "import subprocess,sys;"
        "child=subprocess.Popen([sys.executable,'-c'," + repr(child_code) + "]);"
        "print(child.pid, flush=True)"
    )
    started = time.monotonic()
    stdout, _stderr, returncode, exceeded = opencode._run_bounded(
        [sys.executable, "-c", parent_code],
        timeout=10,
        max_output_bytes=1024,
        env={"PATH": os.environ.get("PATH", "")},
        cwd=str(opencode.SAFE_CWD),
    )

    assert returncode == 0
    assert exceeded is False
    assert time.monotonic() - started < 4.5
    child_pid = int(stdout.strip().splitlines()[0])
    try:
        assert _wait_until_gone(child_pid, timeout=2), (
            f"descendant {child_pid} survived a successful parent exit"
        )
    finally:
        if _pid_alive(child_pid):
            _force_kill(child_pid)
