"""Container sandbox broker: runs commands in disposable Docker containers.

This module provides a trusted broker that wraps a container runtime (Docker by
default) and enforces network isolation, resource limits, non-root execution, and
environment scrubbing. It is the isolation layer behind
:class:`autofix_os.sandbox.executor.ContainerExecutor`, so every repository test
run, compiler invocation and formatter call on the repair path goes through it.
"""

from __future__ import annotations

import dataclasses
import json
import os
import secrets
import shutil
import subprocess
import tempfile
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from autofix_os.domain.errors import SandboxError
from autofix_os.scanners.broker import ExecutionResult as ExecutionResult
from autofix_os.security.path_safety import PathSafetyError
from autofix_os.security.redaction import redact_text

#: Mount path components that must never be exposed to a container: they hold
#: credentials or grant control of the container runtime itself if mounted.
FORBIDDEN_MOUNT_PARTS = frozenset({".ssh", ".aws", ".azure", ".kube", ".gnupg", ".docker"})

#: How long the daemon probe may take. A cold Docker Desktop answers
#: ``docker info`` in tens of seconds (39 on the machine this was measured on),
#: and the scan path is fail-closed: a probe that gives up early turns a
#: working runtime into an "unusable" one and refuses the scan with exit 9.
PROBE_TIMEOUT_SECONDS = 60

#: How long the image probe may take. The daemon is warm by then, and the
#: same reasoning applies: an early give-up would refuse a scan the runtime
#: could have served.
IMAGE_PROBE_TIMEOUT_SECONDS = 30

#: Mount basenames for runtime control sockets and Windows named pipes.
FORBIDDEN_MOUNT_NAMES = frozenset({"docker.sock", "podman.sock", "docker_engine"})

#: Backwards-compatible substring patterns (used only by the docstring check).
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


def _sensitive_mount_targets() -> tuple[Path, ...]:
    """Paths a container mount must never contain, even as an ancestor.

    A component-wise denylist rejects ``~/.ssh`` itself but not the home
    directory or a filesystem root that *contains* it. These are the concrete
    targets an ancestor check compares against.
    """
    home = Path.home()
    targets = [
        home,
        Path("/etc/passwd"),
        Path("/etc/shadow"),
        Path("/var/run/docker.sock"),
        Path("/run/docker.sock"),
    ]
    targets.extend(home / part for part in FORBIDDEN_MOUNT_PARTS)
    targets.append(home / ".config" / "gcloud")
    return tuple(targets)


def _read_capped(stream: Any, cap: int) -> tuple[str, bool]:
    """Up to ``cap + 1`` decoded chars from the start of *stream*.

    The extra char is what tells a caller the output was truncated without
    ever reading the rest of a potentially unbounded file into memory.
    """
    stream.seek(0, os.SEEK_END)
    size = stream.tell()
    stream.seek(0)
    raw = stream.read(min(size, cap + 1))
    return raw.decode("utf-8", errors="replace"), size > cap


@dataclass(frozen=True)
class TmpfsArea:
    """One writable tmpfs area of the container.

    The size is per area, because the areas are not alike: the scratch spaces
    stay small and refuse to execute code, while the area a prefetched
    environment is created in must be big enough for a virtualenv and must let
    the interpreter run - ``noexec`` would stop it from loading the C
    extensions of the installed packages.
    """

    path: str
    size_mb: int = 64
    noexec: bool = True
    nosuid: bool = True

    def docker_option(self) -> str:
        """The ``--tmpfs`` value for this area."""
        options = ["rw", f"size={self.size_mb}m"]
        if self.noexec:
            options.append("noexec")
        if self.nosuid:
            options.append("nosuid")
        return f"{self.path}:{','.join(options)}"


#: The smallest writable area a prefetched virtualenv can be created in. An
#: empty virtualenv with its own interpreter is already larger than that, so a
#: smaller area is refused before the container starts rather than failing
#: inside it.
MINIMUM_VENV_SIZE_MB = 64

#: Where a prefetched environment's virtualenv is created inside the container.
DEFAULT_VENV_AREA_PATH = "/autofix-venv"


def writable_area_problem(policy: ContainerPolicy) -> str | None:
    """Why the writable areas cannot hold a prefetched environment, if they cannot.

    ``None`` means they can. The message names the size in force and the
    smallest one that works, so the operator can fix the configuration
    instead of finding out inside the container.
    """
    area = policy.venv_area
    if area is None:
        return None
    if area.size_mb < MINIMUM_VENV_SIZE_MB:
        return (
            f"the writable area for the prefetched environment ({area.path}) is "
            f"{area.size_mb} MB, but a virtualenv needs at least "
            f"{MINIMUM_VENV_SIZE_MB} MB: raise sandbox.prefetch_venv_mb"
        )
    return None


def writable_area_summary(policy: ContainerPolicy) -> str:
    """One line describing the writable areas in force."""
    parts = [
        f"{area.path}={area.size_mb}MB" + ("" if area.noexec else " (exec allowed)")
        for area in policy.tmpfs
    ]
    area = policy.venv_area
    if area is not None:
        parts.append(
            f"{area.path}={area.size_mb}MB" + ("" if area.noexec else " (exec allowed)")
        )
    return ", ".join(parts)


@dataclass
class ContainerPolicy:
    network_mode: str = "none"
    user: str = "1000:1000"
    memory_limit: str = "512m"
    cpu_limit: str = "1"
    pids_limit: int = 256
    read_only_root: bool = True
    #: The scratch areas. Each carries its own size.
    tmpfs: list[TmpfsArea] = field(
        default_factory=lambda: [TmpfsArea("/tmp"), TmpfsArea("/var/tmp")]
    )
    #: The writable area a prefetched environment is created in. It is the one
    #: area without ``noexec``: the interpreter has to run there.
    venv_area: TmpfsArea = field(
        default_factory=lambda: TmpfsArea(
            DEFAULT_VENV_AREA_PATH, size_mb=256, noexec=False
        )
    )
    cap_drop: list[str] = field(default_factory=lambda: ["ALL"])
    security_opt: list[str] = field(default_factory=lambda: ["no-new-privileges:true"])
    extra_args: list[str] = field(default_factory=list)


class ContainerSandboxBroker:
    """Trusted broker for disposable container execution."""

    def __init__(
        self,
        docker_bin: str = "docker",
        image: str = "autofix-sandbox:scanner-tools",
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
    def binary_available(self) -> bool:
        """True when the container CLI resolves on PATH (daemon not required)."""
        return shutil.which(self.docker_bin) is not None

    def run_captured(
        self,
        cmd: Sequence[str],
        timeout: int = 60,
        tail_chars: int = 4000,
    ) -> tuple[int, str]:
        """Run *cmd* and return its exit code and the tail of its output.

        The output is decoded as UTF-8 with replacement, never with the
        locale encoding: a byte the locale cannot represent would kill the
        reader thread inside ``subprocess``, the exception would never reach
        the caller, and the captured output would be silently truncated - so
        the caller could act on half the truth.

        Only the last *tail_chars* characters are kept, so a huge build log
        never reaches memory or a report.
        """
        with tempfile.TemporaryFile() as log:
            try:
                proc = subprocess.run(
                    list(cmd),
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    timeout=timeout,
                    check=False,
                )
            except subprocess.TimeoutExpired:
                return -1, "command timed out"
            except (OSError, subprocess.SubprocessError) as exc:
                return 126, f"{type(exc).__name__}: {exc}"
            log.seek(0, os.SEEK_END)
            size = log.tell()
            log.seek(max(0, size - tail_chars))
            return proc.returncode, log.read().decode("utf-8", errors="replace")

    def image_present(self, image: str | None = None) -> bool:
        """True when *image* exists locally, so a run cannot silently pull one."""
        img = image or self.image
        bin_path = shutil.which(self.docker_bin) or self.docker_bin
        returncode, _ = self.run_captured(
            [bin_path, "image", "inspect", img], timeout=IMAGE_PROBE_TIMEOUT_SECONDS
        )
        return returncode == 0

    def image_digest(self, image: str | None = None) -> str | None:
        """The immutable digest of a local image, or None when it is absent.

        The digest is the anchor: a tag can be moved, a digest cannot. The
        registry digest is preferred, because that is the one an
        ``image@sha256:...`` reference resolves to; the image id is the
        fallback for an image that was built locally.
        """
        img = image or self.image
        bin_path = shutil.which(self.docker_bin) or self.docker_bin
        returncode, output = self.run_captured(
            [
                bin_path,
                "image",
                "inspect",
                "--format",
                "{{json .RepoDigests}}|{{.Id}}",
                img,
            ],
            timeout=IMAGE_PROBE_TIMEOUT_SECONDS,
        )
        if returncode != 0:
            return None
        raw, _, image_id = output.strip().partition("|")
        try:
            digests = json.loads(raw.strip() or "[]")
        except json.JSONDecodeError:
            digests = []
        if isinstance(digests, list) and digests:
            first = str(digests[0])
            if "@" in first:
                return first.split("@", 1)[1]
        return image_id.strip() or None

    def image_labels(self, image: str | None = None) -> dict[str, str]:
        """The labels an image carries.

        A derived image records what it installed under a label, so the image
        can be checked against what it was built from. An image that is absent
        or carries no labels gives an empty mapping, never a guess.
        """
        img = image or self.image
        bin_path = shutil.which(self.docker_bin) or self.docker_bin
        returncode, output = self.run_captured(
            [
                bin_path,
                "image",
                "inspect",
                "--format",
                "{{json .Config.Labels}}",
                img,
            ],
            timeout=IMAGE_PROBE_TIMEOUT_SECONDS,
        )
        if returncode != 0:
            return {}
        try:
            data = json.loads(output.strip() or "{}")
        except json.JSONDecodeError:
            return {}
        if not isinstance(data, dict):
            return {}
        return {str(key): str(value) for key, value in data.items()}

    def is_available(self) -> bool:
        bin_path = shutil.which(self.docker_bin) or self.docker_bin
        returncode, _ = self.run_captured(
            [bin_path, "info"],
            # A cold Docker Desktop answers `docker info` in tens of seconds (39
            # on the machine this was built on). The scan path is fail-closed,
            # so a probe that gives up too early turns a working runtime into
            # an "unusable" one and refuses the scan.
            timeout=PROBE_TIMEOUT_SECONDS,
        )
        return returncode == 0

    def runtime_ready(self) -> tuple[bool, str]:
        """Whether the docker CLI and the daemon are usable, and why not."""
        if not self.binary_available():
            return False, f"Docker CLI '{self.docker_bin}' was not found on PATH."
        if not self.is_available():
            return False, "The Docker daemon is not responding."
        return True, "Docker runtime ready."

    def runtime_remediation(self) -> str:
        """What the operator can do about an unusable container runtime."""
        return (
            "Start Docker and ensure the configured sandbox image is present, or -- for "
            'a trusted local repository only -- explicitly set sandbox.runtime = "process" '
            "and accept host execution."
        )

    # ------------------------------------------------------------------ #
    # image build
    # ------------------------------------------------------------------ #
    def build_image(
        self,
        context: Path,
        image: str | None = None,
        timeout: int = 1800,
        tail_chars: int = 4000,
        build_args: Sequence[str] | None = None,
    ) -> tuple[int, str]:
        """Build *image* from the Dockerfile in *context* with the docker CLI.

        ``build_args`` are passed to the build as ``--build-arg`` pairs, so
        the tool versions the manifest names reach the image instead of
        whatever is latest.

        Returns ``(returncode, output)``. The build's *real* outcome is
        reported: a build that exits 0 but leaves no image behind is a
        failure, so the caller can never announce an image that is not
        there. Nothing is ever built on the host and no other runtime is
        tried: the point of the image is that the container path can be
        exercised for real.
        """
        img = image or self.image
        bin_path = shutil.which(self.docker_bin) or self.docker_bin
        cmd = [bin_path, "build", "-t", img]
        for arg in build_args or []:
            cmd += ["--build-arg", str(arg)]
        cmd.append(str(context))
        returncode, output = self.run_captured(
            cmd, timeout=timeout, tail_chars=tail_chars
        )
        if returncode == 0 and not self.image_present(img):
            return 1, (
                output
                + "\n[the build reported success but the image "
                + f"'{img}' is not present afterwards]"
            )
        return returncode, output

    # ------------------------------------------------------------------ #
    # core execution
    # ------------------------------------------------------------------ #
    def _force_remove(self, name: str) -> None:
        """Best-effort stop/remove of a named container.

        Called after the Docker *client* was killed by a timeout or a
        cancellation: without this the container (and its mount of the
        worktree) would keep running. ``run_captured`` already bounds the
        attempt and never raises for a missing binary or a slow daemon.
        """
        docker = shutil.which(self.docker_bin) or self.docker_bin
        self.run_captured([docker, "rm", "-f", name], timeout=15)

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
        # A name is what makes the container killable after the client is
        # killed by the timeout: --rm alone only removes it when it exits.
        container_name = f"autofix-run-{secrets.token_hex(8)}"

        cmd = self.build_docker_command(
            command=list(command),
            cwd=cwd_path,
            env_overrides=env_overrides or kwargs.get("env") or {},
            writable=writable,
            mounts=mounts or [],
            policy=effective_policy,
            image=effective_image,
            container_name=container_name,
        )

        start = time.time()
        timed_out = False
        missing_executable = ""
        # Capture into files, not memory: a repository test can print
        # gigabytes, and only the bounded head is ever read back.
        with tempfile.TemporaryFile() as out_log, tempfile.TemporaryFile() as err_log:
            try:
                proc = subprocess.run(
                    cmd,
                    stdout=out_log,
                    stderr=err_log,
                    timeout=timeout,
                    check=False,
                )
                exit_code = proc.returncode
            except subprocess.TimeoutExpired:
                timed_out = True
                exit_code = -1
                self._force_remove(container_name)
            except FileNotFoundError as exc:
                missing_executable = str(exc)
                exit_code = 127
            except BaseException:
                # Cancellation (KeyboardInterrupt) must not leave the container
                # running either.
                self._force_remove(container_name)
                raise

            stdout, out_truncated = _read_capped(out_log, max_output_bytes)
            stderr, err_truncated = _read_capped(err_log, max_output_bytes)
        if missing_executable:
            stderr = missing_executable
        duration = time.time() - start

        # Sanitize and redact sensitive tokens/credentials from output
        stdout = redact_text(stdout)
        stderr = redact_text(stderr)

        truncated = out_truncated or err_truncated
        if len(stdout) > max_output_bytes:
            stdout = stdout[:max_output_bytes] + "\n[TRUNCATED]"
        if len(stderr) > max_output_bytes:
            stderr = stderr[:max_output_bytes] + "\n[TRUNCATED]"

        result = ExecutionResult(
            exit_code=exit_code,
            stdout=stdout,
            stderr=stderr,
            timed_out=timed_out,
            duration_seconds=duration,
            command=list(command),
        )
        # The truncation flag is the signal the host path carries (the
        # sibling change in scanners/); the container path carries it too, so
        # an adapter can tell a truncated report from a malformed one.
        if truncated:
            result = dataclasses.replace(result, truncated=True)
        return result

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
        """Reject mounts that would leak credentials or the container runtime.

        Validation is component-wise on the *resolved* path, so it cannot be
        walked around with ``..``, an NT short name, or a different separator.
        Windows named-pipe forms (``//./pipe/docker_engine``) are rejected
        before resolution, because they do not resolve to a usable path.
        """
        raw = str(src).replace("\\", "/").strip().lower()
        if raw.startswith("//./pipe") or raw.startswith("//?/pipe") or raw.startswith("pipe:"):
            raise PathSafetyError(f"forbidden container mount (named pipe): {src}")
        try:
            resolved = Path(src).expanduser().resolve()
        except OSError as exc:
            raise PathSafetyError(f"cannot resolve container mount: {src}") from exc
        parts = [part.lower() for part in resolved.parts if part not in ("", "/", "\\")]
        for part in parts:
            if part in FORBIDDEN_MOUNT_PARTS:
                raise PathSafetyError(f"forbidden container mount: {src}")
        name = resolved.name.lower()
        if name in FORBIDDEN_MOUNT_NAMES or name.endswith(".sock"):
            raise PathSafetyError(f"forbidden container mount: {src}")
        if len(parts) >= 2 and parts[-2:] == [".config", "gcloud"]:
            raise PathSafetyError(f"forbidden container mount: {src}")
        # An ancestor of a sensitive path exposes it just as surely as the
        # path itself: mounting the home directory or a filesystem root
        # must not pass merely because its own components look innocuous.
        for target in _sensitive_mount_targets():
            try:
                sensitive = target.expanduser().resolve(strict=False)
            except OSError:
                continue
            if sensitive == resolved or sensitive.is_relative_to(resolved):
                raise PathSafetyError(
                    f"forbidden container mount (contains {target}): {src}"
                )

    def build_docker_command(
        self,
        command: list[str],
        cwd: Path,
        env_overrides: dict[str, str],
        writable: bool = False,
        mounts: list[tuple[str, str, str]] | None = None,
        policy: ContainerPolicy | None = None,
        image: str | None = None,
        container_name: str | None = None,
    ) -> list[str]:
        pol = policy or self.policy
        img = image or self.image
        # A writable area that cannot hold the environment is a named
        # precondition failure, not a surprise inside the container.
        problem = writable_area_problem(pol)
        if problem is not None:
            raise SandboxError(problem)
        docker = shutil.which(self.docker_bin) or self.docker_bin
        args: list[str] = [docker, "run", "--rm", "--init", "--pull", "never"]
        if container_name:
            args += ["--name", container_name]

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

        # Writable areas: the scratch spaces, and - when the operator prefetches
        # an environment - the area its virtualenv is created in. The scratch
        # spaces refuse to execute code; the venv area does not, because the
        # interpreter has to run there.
        for area in pol.tmpfs:
            args += ["--tmpfs", area.docker_option()]
        if pol.venv_area is not None:
            args += ["--tmpfs", pol.venv_area.docker_option()]

        # repository mount check and mount
        self._validate_mount(str(cwd))
        mode = "rw" if writable else "ro"
        args += ["-v", f"{str(cwd)}:{self.workdir}:{mode}"]
        args += ["-w", self.workdir]

        # extra mounts
        for src, dst, m in mounts or []:
            self._validate_mount(src)
            args += ["-v", f"{src}:{dst}:{m}"]

        # env: minimal, scrubbed (host env AND caller-supplied overrides)
        env = self._scrub_env(dict(os.environ))
        overrides = self._scrub_env({str(k): str(v) for k, v in (env_overrides or {}).items()})
        env.update(overrides)
        env.setdefault("NO_PROXY", "*")
        env.setdefault("HTTP_PROXY", "")
        env.setdefault("HTTPS_PROXY", "")
        # Only pass a small allow-list of benign vars. PATH is deliberately
        # NOT among them: the host PATH overrides the image's own PATH, so on
        # Windows nothing in the image resolves (every run then fails with
        # exit 127), and it leaks the operator's directory layout into the
        # container.
        for key in ("LANG", "LC_ALL", "PYTHONUNBUFFERED", "NO_PROXY", "HTTP_PROXY", "HTTPS_PROXY"):
            if key in env:
                args += ["-e", f"{key}={env[key]}"]
        for k, v in overrides.items():
            if k.upper() == "PATH":
                continue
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


def get_broker(**kwargs: Any) -> ContainerSandboxBroker:
    return ContainerSandboxBroker(**kwargs)
