"""Sandbox broker: runs commands in isolated subprocess with limits."""

from __future__ import annotations

import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path


@dataclass
class ExecutionResult:
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool
    duration_seconds: float
    command: list[str]


def run_command(
    command: list[str],
    cwd: Path,
    timeout: int = 300,
    env_overrides: dict | None = None,
    max_output_bytes: int = 1_000_000,
) -> ExecutionResult:
    """Run a command with timeout and output caps. Network not explicitly blocked here;
    callers must pass a scrubbed env without proxy/credentials. For stronger isolation,
    route through a container runtime in production."""
    env = dict(os.environ)
    # Remove common secret-bearing env vars from child environment
    for k in list(env.keys()):
        if any(s in k.upper() for s in ("TOKEN", "SECRET", "PASSWORD", "KEY", "CREDENTIAL")):
            env.pop(k, None)
    if env_overrides:
        env.update(env_overrides)
    # Deny network by default hint (best-effort; real enforcement is container policy)
    env.setdefault("NO_PROXY", "*")
    start = time.time()
    timed_out = False
    try:
        proc = subprocess.run(
            command,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
            check=False,
        )
        stdout = proc.stdout
        stderr = proc.stderr
        exit_code = proc.returncode
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        stdout = (exc.stdout or "") if isinstance(exc.stdout, str) else ""
        stderr = (exc.stderr or "") if isinstance(exc.stderr, str) else ""
        exit_code = -1
        # kill process group handled by timeout; best-effort
    except FileNotFoundError as exc:
        stdout = ""
        stderr = str(exc)
        exit_code = 127
    duration = time.time() - start
    if len(stdout) > max_output_bytes:
        stdout = stdout[:max_output_bytes] + "\n[TRUNCATED]"
    if len(stderr) > max_output_bytes:
        stderr = stderr[:max_output_bytes] + "\n[TRUNCATED]"
    return ExecutionResult(exit_code=exit_code, stdout=stdout, stderr=stderr, timed_out=timed_out, duration_seconds=duration, command=command)