"""Process-tree termination for the scanner broker.

The contract under test: a normal command still returns its captured output and
exit code, and a timed-out command takes its whole descendant tree with it.
The grandchild test exercises ``taskkill /T /F`` on Windows and
``killpg`` + SIGKILL escalation on POSIX. On a Windows host the POSIX branch is
executed through WSL Ubuntu's ``python3`` when it is available (and skipped with
a stated reason when it is not); on POSIX hosts it runs natively.
"""

from __future__ import annotations

import contextlib
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

from autofix_os.scanners.broker import run_command

GRANDCHILD_SCRIPT = """
import subprocess, sys, time

child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
print(child.pid, flush=True)
time.sleep(120)
"""


def _pid_alive(pid: int) -> bool:
    if os.name == "nt":
        completed = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        return str(pid) in completed.stdout
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _force_kill(pid: int) -> None:
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    else:
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, 9)


def _wait_until_gone(pid: int, timeout: float = 20.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not _pid_alive(pid):
            return True
        time.sleep(0.1)
    return not _pid_alive(pid)


def test_normal_completion_preserves_output_and_exit_code(tmp_path: Path) -> None:
    script = (
        "import sys\n"
        "print('stdout-line')\n"
        "print('stderr-line', file=sys.stderr)\n"
        "sys.exit(7)\n"
    )

    result = run_command([sys.executable, "-c", script], cwd=tmp_path, timeout=60)

    assert result.exit_code == 7
    assert result.timed_out is False
    assert "stdout-line" in result.stdout
    assert "stderr-line" in result.stderr
    assert result.duration_seconds >= 0
    assert result.command[0] == sys.executable


def test_missing_executable_returns_127(tmp_path: Path) -> None:
    result = run_command(
        ["definitely-not-a-real-executable-autofix-os"], cwd=tmp_path, timeout=10
    )

    assert result.exit_code == 127
    assert result.timed_out is False
    assert result.stdout == ""
    assert result.stderr


def test_timeout_kills_spawned_grandchild(tmp_path: Path) -> None:
    result = run_command(
        [sys.executable, "-c", GRANDCHILD_SCRIPT], cwd=tmp_path, timeout=2
    )

    assert result.timed_out is True
    assert result.exit_code == -1
    lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
    assert lines, f"parent did not report the grandchild pid: {result!r}"
    grandchild_pid = int(lines[0])
    try:
        assert _wait_until_gone(grandchild_pid), (
            f"grandchild pid {grandchild_pid} survived broker timeout; "
            f"platform={os.name}, stdout={result.stdout!r}, stderr={result.stderr!r}"
        )
    finally:
        if _pid_alive(grandchild_pid):
            _force_kill(grandchild_pid)

# ---------------------------------------------------------------------------
# POSIX killpg + SIGKILL escalation (native on POSIX, via WSL Ubuntu on Windows)
# ---------------------------------------------------------------------------
POSIX_KILLPG_PROBE = r'''
import importlib.util
import os
import sys
import time

broker_path, workdir = sys.argv[1], sys.argv[2]
spec = importlib.util.spec_from_file_location("_autofix_broker_under_test", broker_path)
if spec is None or spec.loader is None:
    raise SystemExit("could not load broker module")
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)

PARENT = """
import signal, subprocess, sys, time
signal.signal(signal.SIGTERM, signal.SIG_IGN)
child = subprocess.Popen(
    [sys.executable, "-c",
     "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(120)"]
)
print(child.pid, flush=True)
time.sleep(120)
"""

result = module.run_command([sys.executable, "-c", PARENT], cwd=workdir, timeout=2)
if not result.timed_out or result.exit_code != -1:
    raise SystemExit(
        f"timeout semantics changed: timed_out={result.timed_out} exit={result.exit_code}"
    )
lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
if not lines:
    raise SystemExit(f"grandchild pid missing; stdout={result.stdout!r} stderr={result.stderr!r}")
pid = int(lines[0])

def alive(candidate):
    try:
        os.kill(candidate, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True

for _ in range(150):
    if not alive(pid):
        break
    time.sleep(0.1)
if alive(pid):
    try:
        os.kill(pid, 9)
    except ProcessLookupError:
        pass
    raise SystemExit(f"grandchild {pid} survived SIGKILL escalation")
print("POSIX_KILLPG_OK")
'''


def _wsl_python() -> list[str] | None:
    if os.name != "nt":
        return None
    for distro in ("Ubuntu", "Ubuntu-24.04", "Ubuntu-22.04"):
        try:
            probe = subprocess.run(
                ["wsl", "-d", distro, "-e", "python3", "--version"],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if probe.returncode == 0:
            return ["wsl", "-d", distro, "-e", "python3"]
    return None


def _wsl_path(path: Path) -> str:
    text = path.resolve().as_posix()
    match = re.match(r"^([A-Za-z]):/(.*)$", text)
    if match is None:
        return text
    return f"/mnt/{match.group(1).lower()}/{match.group(2)}"


def test_posix_killpg_escalates_to_sigkill(tmp_path: Path) -> None:
    probe_file = tmp_path / "posix_killpg_probe.py"
    probe_file.write_text(POSIX_KILLPG_PROBE, encoding="utf-8")
    broker_path = (
        Path(__file__).resolve().parents[2]
        / "src"
        / "autofix_os"
        / "scanners"
        / "broker.py"
    )
    if os.name == "nt":
        launcher = _wsl_python()
        if launcher is None:
            pytest.skip(
                "POSIX killpg/SIGKILL needs a POSIX host; WSL Ubuntu python3 is unavailable"
            )
        command = launcher + [_wsl_path(probe_file), _wsl_path(broker_path), "/tmp"]
    else:
        command = [sys.executable, str(probe_file), str(broker_path), str(tmp_path)]
    completed = subprocess.run(
        command, capture_output=True, text=True, timeout=240, check=False
    )
    assert completed.returncode == 0, (completed.stdout, completed.stderr)
    assert "POSIX_KILLPG_OK" in completed.stdout