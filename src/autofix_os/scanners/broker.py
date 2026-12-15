"""Sandbox broker: runs commands in isolated subprocess with limits."""

from __future__ import annotations

import contextlib
import inspect
import logging
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

if not __package__:
    # broker.py is also loaded by path by tests/unit/test_process_tree.py (its
    # WSL POSIX probe), where the autofix_os package is not on sys.path.
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from autofix_os.security.env import build_child_env

logger = logging.getLogger(__name__)

#: How long to wait for a terminated process tree to disappear before escalating.
_TERMINATE_GRACE_SECONDS = 5.0

#: Hard cap on the Windows ``taskkill`` helper process itself.
_TASKKILL_TIMEOUT_SECONDS = 15

#: The output cap the runner applies when the caller names none. It is the
#: cap the shipped configuration declares (``scanners.max_output_bytes``), not
#: a smaller hard-coded default: a real report of a large repository is
#: megabytes, and cutting it silently turned a valid report into a parse
#: error.
DEFAULT_MAX_OUTPUT_BYTES = 10_000_000


@dataclass
class ExecutionResult:
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool
    duration_seconds: float
    command: list[str]
    #: True when the runner cut the output at the cap. The flag is the
    #: authoritative signal: the "[TRUNCATED]" marker is only a hint, and a
    #: cut report must never be reported as a malformed one.
    truncated: bool = False


def _spawn(command: list[str], cwd: Path, env: dict[str, str]) -> subprocess.Popen[str]:
    """Start *command* in a fresh process group/session so the tree can be killed.

    The output is decoded explicitly. The locale encoding (cp1252 on some
    Windows hosts) cannot decode every byte a child may write, and a strict
    decode kills the reader thread: the exception never reaches the caller,
    the captured output is silently truncated, and the caller acts on half the
    truth. ``errors="replace"`` costs the undecodable byte and nothing else.
    """
    if os.name == "nt":
        return subprocess.Popen(
            command,
            cwd=str(cwd),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            # ``CREATE_NEW_PROCESS_GROUP`` only exists in the Windows build of
            # the subprocess module. Reading it through getattr keeps the
            # module importable and type-checkable on POSIX, where the branch
            # above is never taken.
            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        )
    return subprocess.Popen(
        command,
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        start_new_session=True,
    )


def _wait_for_exit(proc: subprocess.Popen[str], seconds: float) -> bool:
    deadline = time.time() + seconds
    while time.time() < deadline:
        if proc.poll() is not None:
            return True
        time.sleep(0.05)
    return proc.poll() is not None


def _terminate_windows_tree(proc: subprocess.Popen[str]) -> None:
    """Terminate *proc* and all descendants with ``taskkill /T /F``.

    The Windows standard library has no process-group kill, so the system
    ``taskkill`` walks the parent/child tree. If it is missing or fails, only the
    direct child is killed (the documented fallback).
    """
    system_root = os.environ.get("SYSTEMROOT") or os.environ.get("WINDIR") or r"C:\Windows"
    taskkill = str(Path(system_root) / "System32" / "taskkill.exe")
    try:
        completed = subprocess.run(
            [taskkill, "/PID", str(proc.pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=_TASKKILL_TIMEOUT_SECONDS,
            check=False,
        )
        if completed.returncode == 0:
            return
    except (OSError, subprocess.SubprocessError):
        pass
    proc.kill()


def _terminate_posix_tree(proc: subprocess.Popen[str]) -> None:
    """SIGTERM the child's process group, escalating to SIGKILL if it survives."""
    killpg = getattr(os, "killpg", None)
    getpgid = getattr(os, "getpgid", None)
    if killpg is None or getpgid is None:
        proc.kill()
        return
    try:
        pgid = getpgid(proc.pid)
    except ProcessLookupError:
        return
    try:
        killpg(pgid, signal.SIGTERM)
    except ProcessLookupError:
        return
    if _wait_for_exit(proc, _TERMINATE_GRACE_SECONDS):
        return
    sigkill = getattr(signal, "SIGKILL", signal.SIGTERM)
    with contextlib.suppress(ProcessLookupError):
        killpg(pgid, sigkill)


def _terminate_process_tree(proc: subprocess.Popen[str]) -> None:
    """Kill *proc* and its descendants, then wait and escalate once more if needed."""
    if proc.poll() is not None:
        return
    if os.name == "nt":
        _terminate_windows_tree(proc)
    else:
        _terminate_posix_tree(proc)
    try:
        proc.wait(timeout=_TERMINATE_GRACE_SECONDS)
    except subprocess.TimeoutExpired:
        proc.kill()
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=_TERMINATE_GRACE_SECONDS)


def _cut_output(text: str, cap: int) -> tuple[str, bool]:
    """Cut *text* at *cap*; report whether it was cut."""
    if len(text) > cap:
        return text[:cap] + "\n[TRUNCATED]", True
    return text, False


def _apply_cap(result: ExecutionResult, max_output_bytes: int) -> ExecutionResult:
    """Apply the cap to a result and record whether it was cut.

    A broker outside this module may cut the output without saying so (the
    container broker does), so the length is the evidence: the flag is what
    the adapters read, so it has to be right on every path.
    """
    stdout, stdout_cut = _cut_output(result.stdout, max_output_bytes)
    stderr, stderr_cut = _cut_output(result.stderr, max_output_bytes)
    truncated = bool(getattr(result, "truncated", False)) or stdout_cut or stderr_cut
    if not truncated and stdout == result.stdout and stderr == result.stderr:
        return result
    try:
        return replace(result, stdout=stdout, stderr=stderr, truncated=truncated)
    except TypeError:  # pragma: no cover - a foreign result object
        return result


def run_command(
    command: list[str],
    cwd: Path,
    timeout: int = 300,
    env_overrides: dict[str, str] | None = None,
    max_output_bytes: int = DEFAULT_MAX_OUTPUT_BYTES,
) -> ExecutionResult:
    """Run a command with timeout and output caps. Network not explicitly blocked here;
    callers must pass a scrubbed env without proxy/credentials. For stronger isolation,
    route through a container runtime in production.

    The child starts in its own process group/session. On timeout the whole
    descendant tree is terminated before output is drained, so a scanner that
    spawned a daemon cannot outlive its timeout. Normal completion and timeout
    exit semantics (``timed_out``, ``exit_code == -1``) are unchanged.

    The output cap is the one the caller declares (the adapter's declared,
    configured cap), never a smaller hard-coded default: a real report of a
    large repository is megabytes, and cutting it silently turned a valid
    report into a parse error. A cut output is reported as ``truncated``, and
    the same cap applies to stderr.

    This is the single choke point where scanner tools are spawned. When a
    sandbox runtime is in force, the operator's scanner tools run inside it
    through the context-local seam
    (:mod:`autofix_os.sandbox.seam`); the seam applies only inside the
    operation that opened it, so a later scan is back on the host path.
    """
    # Imported here, not at module level: the sandbox package imports the
    # scanner broker (the container broker returns its result type), so a
    # module-level import would be a cycle.
    #
    # The seam is optional: this module is also loaded on its own, by path, in
    # a stripped environment (the POSIX killpg probe) that has neither the
    # application nor its dependencies installed. A missing seam there means
    # the host runner, which is what that environment asks for; it is reported
    # so a production run can never lose the sandbox silently.
    try:
        from autofix_os.sandbox.seam import require_scanner_seam
    except ImportError as exc:  # pragma: no cover - stripped environment only
        logger.warning("scanner seam unavailable (%s); scanner tools run on the host", exc)
        seam = None
    else:
        seam = require_scanner_seam()
    if seam is not None:
        result = seam.run_command(
            list(command),
            Path(cwd),
            timeout,
            env_overrides=env_overrides,
            max_output_bytes=max_output_bytes,
        )
        return _apply_cap(result, max_output_bytes)

    # Positive allowlist, not a denylist: unknown names (AWS_PROFILE,
    # SSH_AUTH_SOCK, GIT_SSH_COMMAND, KUBECONFIG, ...) are dropped (audit H4).
    env = build_child_env(os.environ, env_overrides)
    start = time.time()
    timed_out = False
    try:
        proc = _spawn(command, cwd, env)
    except FileNotFoundError as exc:
        duration = time.time() - start
        return ExecutionResult(
            exit_code=127,
            stdout="",
            stderr=str(exc),
            timed_out=False,
            duration_seconds=duration,
            command=command,
        )

    try:
        stdout, stderr = proc.communicate(timeout=timeout)
        exit_code = proc.returncode
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        exit_code = -1
        _terminate_process_tree(proc)
        try:
            tail_stdout, tail_stderr = proc.communicate(timeout=_TERMINATE_GRACE_SECONDS)
        except subprocess.TimeoutExpired:
            proc.kill()
            tail_stdout, tail_stderr = proc.communicate()
        stdout = tail_stdout or (exc.stdout if isinstance(exc.stdout, str) else "")
        stderr = tail_stderr or (exc.stderr if isinstance(exc.stderr, str) else "")
    duration = time.time() - start
    stdout, stdout_cut = _cut_output(stdout, max_output_bytes)
    stderr, stderr_cut = _cut_output(stderr, max_output_bytes)
    return ExecutionResult(
        exit_code=exit_code,
        stdout=stdout,
        stderr=stderr,
        timed_out=timed_out,
        duration_seconds=duration,
        command=command,
        truncated=stdout_cut or stderr_cut,
    )


@runtime_checkable
class RunCommandBroker(Protocol):
    """A broker object exposing the ``run_command`` execution contract."""

    def run_command(self, command: list[str], cwd: Path, timeout: int = ...) -> ExecutionResult: ...


@runtime_checkable
class RunBroker(Protocol):
    """A broker object exposing the shorter ``run`` execution contract."""

    def run(self, command: list[str], cwd: Path, timeout: int = ...) -> ExecutionResult: ...


# Anything a scanner adapter may be handed as an injected broker: a plain callable,
# an object exposing ``run_command``/``run``, or ``None`` to use the default runner.
BrokerLike = Callable[..., ExecutionResult] | RunCommandBroker | RunBroker | None


def _accepts_max_output_bytes(target: Any) -> bool:
    """True when the broker can be told which output cap applies."""
    try:
        parameters = inspect.signature(target).parameters
    except (TypeError, ValueError):  # pragma: no cover - a C callable
        return False
    if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in parameters.values()):
        return True
    return "max_output_bytes" in parameters


def _invoke(
    target: Callable[..., ExecutionResult],
    command: list[str],
    cwd: Path,
    timeout: int,
    max_output_bytes: int | None,
) -> ExecutionResult:
    """Call *target*, with the output cap when it accepts one."""
    if max_output_bytes is not None and _accepts_max_output_bytes(target):
        return target(
            command, cwd=cwd, timeout=timeout, max_output_bytes=max_output_bytes
        )
    return target(command, cwd=cwd, timeout=timeout)


def run_via_broker(
    broker: BrokerLike,
    command: list[str],
    cwd: Path,
    timeout: int,
    max_output_bytes: int | None = None,
) -> ExecutionResult:
    """Execute *command* through an injected scanner broker.

    Accepted broker shapes, checked in order: a callable invoked as
    ``broker(command, cwd=..., timeout=...)``, an object exposing ``run_command``,
    an object exposing ``run``. ``None`` (or an unrecognised object) falls back to
    :func:`run_command`.

    The output cap travels with the command: the cap the adapter declares must
    reach the runner, or the runner applies a default that has nothing to do
    with the operator's configuration.
    """
    cap = max_output_bytes or DEFAULT_MAX_OUTPUT_BYTES
    if broker is None:
        return run_command(command, cwd=cwd, timeout=timeout, max_output_bytes=cap)
    if callable(broker):
        return _invoke(broker, command, cwd, timeout, max_output_bytes)
    if isinstance(broker, RunCommandBroker):
        return _invoke(broker.run_command, command, cwd, timeout, max_output_bytes)
    if isinstance(broker, RunBroker):
        return _invoke(broker.run, command, cwd, timeout, max_output_bytes)
    return run_command(command, cwd=cwd, timeout=timeout, max_output_bytes=cap)