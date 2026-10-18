"""Container sandbox broker: runs commands in disposable Docker containers.

This module provides a trusted broker that wraps a container runtime (Docker by
default) and enforces network isolation, resource limits, non-root execution, and
environment scrubbing. It mirrors the :func:`autofix_os.scanners.broker.run_command`
contract so scanners can use either implementation interchangeably.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from autofix_os.scanners.broker import ExecutionResult
from autofix_os.security.path_safety import PathSafetyError
from autofix_os.security.redaction import redact_text

FORBIDDEN_MOUNT_PATTERNS = (
    "docker.sock",
    "podman.sock",
    "dockerdesktoplinuxengine",
    ".ssh",
    ".aws",
    ".azure",
    ".kube",
    ".gnupg",
    ".config/gcloud",
    "/etc/shadow",
    "/etc/passwd",
)


@dataclass
class ContainerPolicy:
    network_mode: str = "none"
    user: str = "1000:1000"
    memory_limit: str = "512m"
    cpu_limit: str = "1"
    pids_limit: int = 256
    read_only_root: bool = True
    tmpfs: list[str] = field(default_factory=lambda: ["/tmp", "/var/tmp"])
    cap_drop: list[str] = field(default_factory=lambda: ["ALL"])
    security_opt: list[str] = field(default_factory=lambda: ["no-new-privileges:true"])
    extra_args: list[str] = field(default_factory=list)


class ContainerSandboxBroker:
    """Trusted broker for disposable container execution."""

    def __init__(
        self,
        docker_bin: str = "docker",
        image: str = "python:3.11-slim",
        workdir: str = "/workspace",
        policy: ContainerPolicy | None = None,
        default_timeout: int = 300,
    ) -> None:
        self.docker_bin = docker_bin
        self.image = image
        self.workdir = workdir
        self.policy = policy or ContainerPolicy()
        self.default_timeout = default_timeout

    # ------------------------------------------------------------------ #
    # availability
    # ------------------------------------------------------------------ #
    def is_available(self) -> bool:
        bin_path = shutil.which(self.docker_bin) or self.docker_bin
        try:
            proc = subprocess.run(
                [bin_path, "info"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            return proc.returncode == 0
        except Exception:
            return False

    # ------------------------------------------------------------------ #
    # core execution
    # ------------------------------------------------------------------ #
    def run_command(
        self,
        command: Sequence[str],
        cwd: Path | str,
        timeout: int | None = None,
        env_overrides: dict[str, str] | None = None,
        max_output_bytes: int = 1_000_000,
        writable: bool = False,
        mounts: list[tuple[str, str, str]] | None = None,
        policy: ContainerPolicy | None = None,
        image: str | None = None,
        **kwargs: Any,
    ) -> ExecutionResult:
        timeout = timeout or self.default_timeout
        cwd_path = Path(cwd).resolve()
        effective_policy = policy or self.policy
        effective_image = image or self.image

        cmd = self.build_docker_command(
            command=list(command),
            cwd=cwd_path,
            env_overrides=env_overrides or kwargs.get("env") or {},
            writable=writable,
            mounts=mounts or [],
            policy=effective_policy,
            image=effective_image,
        )

        start = time.time()
        timed_out = False
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout,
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
        except FileNotFoundError as exc:
            stdout = ""
            stderr = str(exc)
            exit_code = 127
        duration = time.time() - start

        # Sanitize and redact sensitive tokens/credentials from output
        stdout = redact_text(stdout)
        stderr = redact_text(stderr)

        if len(stdout) > max_output_bytes:
            stdout = stdout[:max_output_bytes] + "\n[TRUNCATED]"
        if len(stderr) > max_output_bytes:
            stderr = stderr[:max_output_bytes] + "\n[TRUNCATED]"

        return ExecutionResult(
            exit_code=exit_code,
            stdout=stdout,
            stderr=stderr,
            timed_out=timed_out,
            duration_seconds=duration,
            command=list(command),
        )

    # convenience aliases used by callers/tests
    def run(self, *args: Any, **kwargs: Any) -> ExecutionResult:
        return self.run_command(*args, **kwargs)

    def execute(self, *args: Any, **kwargs: Any) -> ExecutionResult:
        return self.run_command(*args, **kwargs)

    def run_in_container(self, *args: Any, **kwargs: Any) -> ExecutionResult:
        return self.run_command(*args, **kwargs)

    def __call__(self, *args: Any, **kwargs: Any) -> ExecutionResult:
        return self.run_command(*args, **kwargs)

    # ------------------------------------------------------------------ #
    # internals
    # ------------------------------------------------------------------ #
    def _scrub_env(self, env: dict[str, str]) -> dict[str, str]:
        out = dict(env)
        for k in list(out.keys()):
            ku = k.upper()
            if any(s in ku for s in ("TOKEN", "SECRET", "PASSWORD", "KEY", "CREDENTIAL", "AUTH")):
                out.pop(k, None)
        return out

    def _validate_mount(self, src: str) -> None:
        src_normalized = src.replace("\\", "/").lower()
        for forbidden in FORBIDDEN_MOUNT_PATTERNS:
            if forbidden in src_normalized:
                raise PathSafetyError(f"forbidden container mount: {src}")

    def build_docker_command(
        self,
        command: list[str],
        cwd: Path,
        env_overrides: dict[str, str],
        writable: bool = False,
        mounts: list[tuple[str, str, str]] | None = None,
        policy: ContainerPolicy | None = None,
        image: str | None = None,
    ) -> list[str]:
        pol = policy or self.policy
        img = image or self.image
        docker = shutil.which(self.docker_bin) or self.docker_bin
        args: list[str] = [docker, "run", "--rm", "--init"]

        # network isolation
        args += ["--network", pol.network_mode]

        # resource limits
        args += ["--memory", pol.memory_limit]
        args += ["--cpus", pol.cpu_limit]
        args += ["--pids-limit", str(pol.pids_limit)]
        args += ["--ulimit", "nofile=256:256"]

        # non-root execution
        args += ["--user", pol.user]

        # security opts and dropped caps
        for sopt in pol.security_opt:
            args += ["--security-opt", sopt]
        for cap in pol.cap_drop:
            args += ["--cap-drop", cap]

        # read-only root filesystem
        if pol.read_only_root:
            args += ["--read-only"]

        # tmpfs scratch space
        for t in pol.tmpfs:
            args += ["--tmpfs", f"{t}:rw,noexec,nosuid,size=64m"]

        # repository mount check and mount
        self._validate_mount(str(cwd))
        mode = "rw" if writable else "ro"
        args += ["-v", f"{str(cwd)}:{self.workdir}:{mode}"]
        args += ["-w", self.workdir]

        # extra mounts
        for src, dst, m in (mounts or []):
            self._validate_mount(src)
            args += ["-v", f"{src}:{dst}:{m}"]

        # env: minimal, scrubbed
        env = self._scrub_env(dict(os.environ))
        env.update(env_overrides or {})
        env.setdefault("NO_PROXY", "*")
        env.setdefault("HTTP_PROXY", "")
        env.setdefault("HTTPS_PROXY", "")
        # Only pass a small allow-list of benign vars
        for key in ("PATH", "LANG", "LC_ALL", "PYTHONUNBUFFERED", "NO_PROXY", "HTTP_PROXY", "HTTPS_PROXY"):
            if key in env:
                args += ["-e", f"{key}={env[key]}"]
        for k, v in (env_overrides or {}).items():
            args += ["-e", f"{k}={v}"]

        args += pol.extra_args

        # image and command
        args += [img]
        args += command
        return args

    # backwards compatibility for internal caller
    _build_docker_command = build_docker_command


# Backwards/alternate names
SandboxBroker = ContainerSandboxBroker
DockerSandboxBroker = ContainerSandboxBroker
ContainerBroker = ContainerSandboxBroker
ContainerSandbox = ContainerSandboxBroker
Sandbox = ContainerSandboxBroker


def get_broker(**kwargs) -> ContainerSandboxBroker:
    return ContainerSandboxBroker(**kwargs)


