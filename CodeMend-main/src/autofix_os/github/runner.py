"""Shell-free command execution for GitHub publication.

Every external command is invoked as an argument vector with an explicit
working directory and timeout, never as a shell string. A finding title, a
branch name, or a patch path therefore cannot be reinterpreted as shell
syntax, and ``shell=True`` is never used anywhere in this package.

Child processes receive a deliberately small environment (see
:data:`ENV_ALLOWLIST`) plus a fixed set of non-interactive overrides. Token
*values* are never read, copied into the child environment explicitly, logged,
or returned: the ``gh`` CLI is expected to own its credentials, and the
helpers here only surface redacted, ANSI-stripped output.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

#: Environment variables copied into a child process. This is intentionally an
#: allowlist rather than a denylist: an unknown variable is dropped instead of
#: being leaked into a subprocess or an error message. It carries no credential
#: values -- only the locations (``GH_CONFIG_DIR``, ``GIT_CONFIG_*``,
#: ``SSH_AUTH_SOCK``) a tool needs to find its own credential store.
ENV_ALLOWLIST: tuple[str, ...] = (
    "PATH",
    "PATHEXT",
    "SystemRoot",
    "SYSTEMROOT",
    "windir",
    "COMSPEC",
    "TEMP",
    "TMP",
    "HOME",
    "USERPROFILE",
    "HOMEDRIVE",
    "HOMEPATH",
    "APPDATA",
    "LOCALAPPDATA",
    "PROGRAMDATA",
    "GH_CONFIG_DIR",
    "XDG_CONFIG_HOME",
    "GIT_CONFIG_GLOBAL",
    "GIT_CONFIG_SYSTEM",
    "GIT_CONFIG_NOSYSTEM",
    "GIT_SSH",
    "GIT_SSH_COMMAND",
    "SSH_AUTH_SOCK",
    "LANG",
    "LC_ALL",
)

#: Forced for every child. Prompts are disabled because a terminal-first
#: command must never block on an invisible stdin; colour is disabled because
#: escape sequences are stripped downstream anyway and are cheaper to never
#: emit. ``GIT_TERMINAL_PROMPT=0`` also turns a missing credential into a fast,
#: deterministic failure instead of a hang.
ENV_FORCED: dict[str, str] = {
    "GIT_TERMINAL_PROMPT": "0",
    "GCM_INTERACTIVE": "Never",
    "GH_PROMPT_DISABLED": "1",
    "GH_NO_UPDATE_NOTIFIER": "1",
    "GH_PAGER": "cat",
    "PAGER": "cat",
    "NO_COLOR": "1",
    "CLICOLOR": "0",
    "PYTHONIOENCODING": "utf-8",
    "PYTHONUTF8": "1",
}

#: Return code synthesised when the executable could not be found at all.
EXECUTABLE_NOT_FOUND = 127

#: Return code synthesised for an OS-level launch failure.
LAUNCH_FAILED = 126


@dataclass(frozen=True)
class CommandResult:
    """The observable result of one argument-vector execution.

    ``stdout``/``stderr`` hold decoded text (from :meth:`run`);
    ``stdout_bytes``/``stderr_bytes`` hold raw bytes (from :meth:`run_bytes`).
    Exactly one of the text/bytes pairs is populated per call.
    """

    argv: tuple[str, ...]
    returncode: int
    stdout: str = ""
    stderr: str = ""
    stdout_bytes: bytes = b""
    stderr_bytes: bytes = b""
    timed_out: bool = False

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out

    @property
    def combined_output(self) -> str:
        return f"{self.stdout}\n{self.stderr}"


class CommandRunner(Protocol):
    """Injection point for tests: run an argv array, return its result."""

    def run(
        self,
        argv: Sequence[str],
        *,
        cwd: Path | None = None,
        timeout: float = 60.0,
        input_text: str | None = None,
    ) -> CommandResult: ...

    def run_bytes(
        self,
        argv: Sequence[str],
        *,
        cwd: Path | None = None,
        timeout: float = 60.0,
        input_bytes: bytes | None = None,
    ) -> CommandResult: ...


def build_minimal_env(base: Mapping[str, str] | None = None) -> dict[str, str]:
    """Return the filtered child environment derived from *base* (or ``os.environ``)."""
    source: Mapping[str, str] = os.environ if base is None else base
    env: dict[str, str] = {key: source[key] for key in ENV_ALLOWLIST if key in source}
    env.update(ENV_FORCED)
    return env


class SubprocessRunner:
    """Default :class:`CommandRunner`: ``subprocess.run`` with argv/cwd/timeout.

    ``env_overrides`` is applied *after* the minimal environment, which is how
    tests prepend a fake ``gh`` directory to ``PATH``.
    """

    def __init__(
        self,
        *,
        base_env: Mapping[str, str] | None = None,
        env_overrides: Mapping[str, str] | None = None,
    ) -> None:
        self._env = build_minimal_env(base_env)
        if env_overrides:
            self._env.update(env_overrides)

    @property
    def env(self) -> Mapping[str, str]:
        return dict(self._env)

    def run(
        self,
        argv: Sequence[str],
        *,
        cwd: Path | None = None,
        timeout: float = 60.0,
        input_text: str | None = None,
    ) -> CommandResult:
        args = [str(part) for part in argv]
        try:
            proc = subprocess.run(
                args,
                cwd=str(cwd) if cwd is not None else None,
                input=input_text,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                check=False,
                env=self._env,
                shell=False,
            )
        except FileNotFoundError:
            return CommandResult(
                argv=tuple(args),
                returncode=EXECUTABLE_NOT_FOUND,
                stderr=f"executable not found on PATH: {args[0]}",
            )
        except subprocess.TimeoutExpired as exc:
            return CommandResult(
                argv=tuple(args),
                returncode=LAUNCH_FAILED,
                stdout=_as_text(exc.stdout),
                stderr=_as_text(exc.stderr) or f"command timed out after {timeout:g}s",
                timed_out=True,
            )
        except OSError as exc:
            return CommandResult(
                argv=tuple(args),
                returncode=LAUNCH_FAILED,
                stderr=f"{type(exc).__name__}: {exc}",
            )
        return CommandResult(
            argv=tuple(args),
            returncode=proc.returncode,
            stdout=proc.stdout or "",
            stderr=proc.stderr or "",
        )

    # -- bytes ---------------------------------------------------------------

    def run_bytes(
        self,
        argv: Sequence[str],
        *,
        cwd: Path | None = None,
        timeout: float = 60.0,
        input_bytes: bytes | None = None,
    ) -> CommandResult:
        """Run *argv* and return raw stdout/stderr bytes without text decoding.

        Unlike :meth:`run`, no ``encoding``/``errors`` conversion is applied,
        so binary payloads (Git blobs, images, compiled assets) pass through
        byte-for-byte. This is the transport seam :class:`BlobRestorer` uses
        to restore patch-relevant files verbatim.
        """
        args = [str(part) for part in argv]
        try:
            proc = subprocess.run(
                args,
                cwd=str(cwd) if cwd is not None else None,
                input=input_bytes,
                capture_output=True,
                timeout=timeout,
                check=False,
                env=self._env,
                shell=False,
            )
        except FileNotFoundError:
            return CommandResult(
                argv=tuple(args),
                returncode=EXECUTABLE_NOT_FOUND,
                stderr_bytes=f"executable not found on PATH: {args[0]}".encode("utf-8"),
            )
        except subprocess.TimeoutExpired as exc:
            return CommandResult(
                argv=tuple(args),
                returncode=LAUNCH_FAILED,
                stdout_bytes=exc.stdout or b"",
                stderr_bytes=exc.stderr or b"command timed out after {:g}s".format(timeout).encode("utf-8"),
                timed_out=True,
            )
        except OSError as exc:
            return CommandResult(
                argv=tuple(args),
                returncode=LAUNCH_FAILED,
                stderr_bytes=f"{type(exc).__name__}: {exc}".encode("utf-8"),
            )
        return CommandResult(
            argv=tuple(args),
            returncode=proc.returncode,
            stdout_bytes=proc.stdout or b"",
            stderr_bytes=proc.stderr or b"",
        )


def _as_text(value: str | bytes | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


@dataclass(frozen=True)
class CommandCall:
    """One recorded invocation, for deterministic assertions in tests."""

    argv: tuple[str, ...]
    cwd: Path | None
    timeout: float
    input_text: str | None


#: A test responder receives the recorded call and returns its result.
Responder = Callable[[Sequence[str], Path | None, float, str | None], CommandResult]


@dataclass
class RecordingCommandRunner:
    """Test double: records calls and answers them from a responder or delegate.

    Tests use this to prove exactly which argv arrays were built, and to make
    one program (``git``) execute for real while another (``gh``) is simulated.
    It lives in the package, next to ``scanners/fake_adapter.py``, so both the
    unit and integration suites can share one double.
    """

    responder: Responder | None = None
    delegate: CommandRunner | None = None
    calls: list[CommandCall] = field(default_factory=list)

    def run(
        self,
        argv: Sequence[str],
        *,
        cwd: Path | None = None,
        timeout: float = 60.0,
        input_text: str | None = None,
    ) -> CommandResult:
        call = CommandCall(
            argv=tuple(str(part) for part in argv),
            cwd=cwd,
            timeout=timeout,
            input_text=input_text,
        )
        self.calls.append(call)
        if self.responder is not None:
            return self.responder(call.argv, cwd, timeout, input_text)
        if self.delegate is not None:
            return self.delegate.run(argv, cwd=cwd, timeout=timeout, input_text=input_text)
        return CommandResult(argv=call.argv, returncode=0)

    def run_bytes(
        self,
        argv: Sequence[str],
        *,
        cwd: Path | None = None,
        timeout: float = 60.0,
        input_bytes: bytes | None = None,
    ) -> CommandResult:
        call = CommandCall(
            argv=tuple(str(part) for part in argv),
            cwd=cwd,
            timeout=timeout,
            input_text=None,
        )
        self.calls.append(call)
        if self.responder is not None:
            return self.responder(call.argv, cwd, timeout, None)
        if self.delegate is not None:
            return self.delegate.run_bytes(argv, cwd=cwd, timeout=timeout, input_bytes=input_bytes)
        return CommandResult(argv=call.argv, returncode=0)

    @property
    def programs(self) -> list[str]:
        return [Path(call.argv[0]).name for call in self.calls if call.argv]

    def calls_for(self, program: str, *, subcommand: Sequence[str] = ()) -> list[CommandCall]:
        """Recorded calls whose executable is *program*.

        Executable suffixes (``.exe``/``.cmd``/``.bat``/``.com``) are ignored so
        ``calls_for("gh")`` matches both a real ``gh`` and a Windows ``gh.cmd``
        fake on ``PATH``. ``subcommand`` narrows further: every token must
        appear, in order, immediately after the executable, skipping git's
        global ``-c key=value`` options.
        """
        wanted = _program_key(program)
        matches: list[CommandCall] = []
        for call in self.calls:
            if not call.argv or _program_key(call.argv[0]) != wanted:
                continue
            if subcommand:
                expected = tuple(part.lower() for part in subcommand)
                tail = tuple(part.lower() for part in call.argv[1 : 1 + len(expected)])
                if tail != expected:
                    stripped: list[str] = []
                    index = 1
                    while index < len(call.argv):
                        if call.argv[index] == "-c" and index + 1 < len(call.argv):
                            index += 2
                            continue
                        stripped.append(call.argv[index].lower())
                        index += 1
                    if tuple(stripped[: len(expected)]) != expected:
                        continue
            matches.append(call)
        return matches


def _program_key(program: str) -> str:
    """Executable identity for matching, ignoring a Windows script suffix."""
    name = Path(program).name.lower()
    for suffix in (".exe", ".cmd", ".bat", ".com"):
        if name.endswith(suffix):
            return name[: -len(suffix)]
    return name
