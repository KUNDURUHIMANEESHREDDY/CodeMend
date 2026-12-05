"""Sandbox execution seam.

Every command that runs repository-controlled content — the repository's test
suite, a compiler over repository source, the formatter used to generate a
patch — goes through one of these executors. There is deliberately no bare ``subprocess`` call on the repair or
verification path, so the operator's ``sandbox.runtime`` decision and the
actual behaviour cannot diverge.

The scanner tools follow the same decision through a context-local seam
(:mod:`autofix_os.sandbox.seam`): the sandbox image
(``docker/sandbox-image/Dockerfile``, image ``autofix-sandbox:scanner-tools``)
carries the scanner tools, so a scanner run inside the container is a real run
of the operator's tools. A tool the image does not carry is reported as
unavailable, never as a clean result.
    The documented trusted-local opt-in: the command runs on the host. It is
    not a hostile-code boundary and is reported as such.
``docker``
    The same command runs inside a disposable container built by
    :class:`~autofix_os.sandbox.container_broker.ContainerSandboxBroker`
    (no network, non-root, dropped capabilities, resource limits).
"""

from __future__ import annotations

import inspect
import shutil
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Protocol

from autofix_os.config.schema import AutoFixConfig
from autofix_os.sandbox.container_broker import (
    DEFAULT_VENV_AREA_PATH,
    ContainerPolicy,
    ContainerSandboxBroker,
    TmpfsArea,
    writable_area_problem,
)
from autofix_os.sandbox.prefetch import PrefetchedEnvironment, PrefetchError
from autofix_os.sandbox.preflight import ContainerProbe, probe_container_sandbox
from autofix_os.scanners.broker import ExecutionResult, run_command


def _accepts_max_output_bytes(target: Any) -> bool:
    """True when the executor can be told which output cap applies.

    The cap is part of the executor contract, but a test double (or any
    other implementation) that does not declare it must keep working, so the
    capability is checked instead of assumed.
    """
    try:
        parameters = inspect.signature(target).parameters
    except (TypeError, ValueError):  # pragma: no cover - a C callable
        return False
    if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in parameters.values()):
        return True
    return "max_output_bytes" in parameters


def _first_line(text: str | None, limit: int = 400) -> str:
    """The first meaningful line of a command's output."""
    for line in (text or "").splitlines():
        if line.strip():
            return line.strip()[:limit]
    return ""


class SandboxExecutor(Protocol):
    """Runs one command under a declared isolation guarantee."""

    runtime: str

    def run(
        self,
        command: Sequence[str],
        cwd: Path,
        timeout: int,
        *,
        writable: bool = False,
        max_output_bytes: int | None = None,
    ) -> ExecutionResult: ...

    def python_command(self, *args: str) -> list[str]:
        """Interpreter prefix for this runtime (host path vs container ``python``)."""
        ...

    def use_prefetched_environment(
        self, environment: PrefetchedEnvironment | None
    ) -> None:
        """Point the executor at a prefetched environment (or clear it)."""
        ...

    def prepare_prefetched_environment(
        self, environment: PrefetchedEnvironment, cwd: Path
    ) -> None:
        """Build the prefetched environment this runtime judges in.

        A runtime that cannot build one must refuse: a silent fall back to the
        image's own packages would grade the patch against a different
        environment than the operator asked for.
        """
        ...


class ProcessExecutor:
    """Host execution. Trusted-local only; explicitly not isolation."""

    runtime = "process"

    def run(
        self,
        command: Sequence[str],
        cwd: Path,
        timeout: int,
        *,
        writable: bool = False,
        max_output_bytes: int | None = None,
    ) -> ExecutionResult:
        # ``writable`` is a container mount concept; the host path is already
        # writable, so it is accepted and ignored to keep one call signature.
        if max_output_bytes is None:
            return run_command(list(command), cwd=Path(cwd), timeout=timeout)
        return run_command(
            list(command),
            cwd=Path(cwd),
            timeout=timeout,
            max_output_bytes=max_output_bytes,
        )

    def python_command(self, *args: str) -> list[str]:
        return [sys.executable, *args]

    def use_prefetched_environment(
        self, environment: PrefetchedEnvironment | None
    ) -> None:
        """The host already has the dependencies: there is nothing to mount.

        The prefetch is a container concern. On the host the suite runs under
        the operator's own environment, and the report says exactly that.
        """
        return None

    def prepare_prefetched_environment(
        self, environment: PrefetchedEnvironment, cwd: Path
    ) -> None:
        """The host runtime refuses: it cannot build a prefetched environment.

        The trusted-local runtime runs the suite under the operator's own
        interpreter. Pretending that is the prefetched environment would blur
        exactly the claim the report has to keep clear, so it refuses with a
        named reason instead.
        """
        raise PrefetchError(
            "the host runtime (runtime=process) cannot build a prefetched "
            "environment: the suite runs under the operator's own interpreter. "
            "Use the container runtime, or turn sandbox.prefetch_dependencies off."
        )


class ContainerExecutor:
    """Container execution through the disposable container broker."""

    runtime = "docker"

    def __init__(
        self,
        broker: ContainerSandboxBroker,
        prefetch: PrefetchedEnvironment | None = None,
    ) -> None:
        self._broker = broker
        self._prefetch = prefetch
        self._prefetch_ready = False

    def run(
        self,
        command: Sequence[str],
        cwd: Path,
        timeout: int,
        *,
        writable: bool = False,
        max_output_bytes: int | None = None,
    ) -> ExecutionResult:
        mounts = self._prefetch.mounts() if self._prefetch is not None else []
        if max_output_bytes is None:
            return self._broker.run_command(
                list(command),
                cwd=Path(cwd),
                timeout=timeout,
                writable=writable,
                mounts=mounts,
            )
        return self._broker.run_command(
            list(command),
            cwd=Path(cwd),
            timeout=timeout,
            writable=writable,
            mounts=mounts,
            max_output_bytes=max_output_bytes,
        )

    @property
    def prefetch(self) -> PrefetchedEnvironment | None:
        """The prefetched environment this executor judges in, if any."""
        return self._prefetch

    def use_prefetched_environment(
        self, environment: PrefetchedEnvironment | None
    ) -> None:
        """Point the executor at a prefetched environment (or clear it)."""
        self._prefetch = environment
        self._prefetch_ready = False

    def prepare_prefetched_environment(
        self, environment: PrefetchedEnvironment, cwd: Path
    ) -> None:
        """Create the virtualenv in the container and install the wheelhouse.

        The environment is created inside the container, on a writable mount,
        and installed from the wheelhouse with no network at all. A failure
        here is a named failure: the judging run must not fall back to the
        image's own packages, because that would grade the patch against a
        different environment than the operator asked for.
        """
        if self._prefetch_ready:
            return
        problem = writable_area_problem(self._broker.policy)
        if problem:
            raise PrefetchError(problem)
        venv_root = Path(environment.venv_root)
        venv_root.mkdir(parents=True, exist_ok=True)
        free = shutil.disk_usage(venv_root).free
        if free < environment.min_bytes:
            raise PrefetchError(
                f"the prefetched environment needs {environment.min_bytes} bytes but "
                f"only {free} are free on the volume holding {venv_root}"
            )
        created = self.run(
            ["python", "-m", "venv", environment.container_venv],
            cwd=Path(cwd),
            timeout=600,
            writable=True,
        )
        if created.exit_code != 0:
            raise PrefetchError(
                "could not create the prefetched virtualenv inside the container: "
                f"{_first_line(created.stderr or created.stdout) or 'venv creation failed'}"
            )
        installed = self.run(
            environment.install_argv(),
            cwd=Path(cwd),
            timeout=900,
            writable=True,
        )
        if installed.exit_code != 0:
            raise PrefetchError(
                "could not install the prefetched dependencies inside the container: "
                f"{_first_line(installed.stderr or installed.stdout) or 'the offline install failed'}"
            )
        self._prefetch_ready = True

    def python_command(self, *args: str) -> list[str]:
        # The image provides the interpreter; the host's sys.executable path
        # does not exist inside the container.
        if self._prefetch is not None and self._prefetch_ready:
            # The judging run uses the environment the operator prefetched on
            # the host, not the image's own packages.
            return [self._prefetch.interpreter, *args]
        return ["python", *args]


class ExecutorScannerBroker:
    """Adapts a :class:`SandboxExecutor` to the scanner seam contract.

    The seam module cannot import this one (that would be a cycle), so the
    adapter lives here and implements the seam's ``run_command`` shape.
    """

    def __init__(self, executor: SandboxExecutor) -> None:
        self._executor = executor

    def run_command(
        self,
        command: list[str],
        cwd: Path,
        timeout: int = 300,
        **kwargs: Any,
    ) -> ExecutionResult:
        """Run *command* under the executor's isolation guarantee.

        The output cap the caller asks for is forwarded: the operator's
        ``scanners.max_output_bytes`` must apply on the container path exactly
        as it does on the host path, or the container cuts a scanner report at
        a default the operator never chose. The environment overrides stay
        host-only: the container applies its own environment policy.
        """
        max_output_bytes = kwargs.get("max_output_bytes")
        extra: dict[str, Any] = {}
        if max_output_bytes is not None and _accepts_max_output_bytes(self._executor.run):
            extra["max_output_bytes"] = max_output_bytes
        return self._executor.run(list(command), Path(cwd), timeout, **extra)


def container_policy(config: AutoFixConfig) -> ContainerPolicy:
    """The policy the JUDGING run uses.

    It is network-denied, always: the judging run executes the repository's
    own test suite and must not reach the network. The one run that may reach
    an index is the dependency prefetch, and it has its own policy
    (:func:`autofix_os.sandbox.prefetch.prefetch_policy`) -- the two are
    separate on purpose.
    """
    return ContainerPolicy(
        network_mode="none",
        read_only_root=bool(config.sandbox.read_only_root),
        cap_drop=list(config.sandbox.drop_capabilities) or ["ALL"],
        # The operator's declared limits are the ones the container runs
        # under: a configured cap that never reached Docker would be
        # decoration. Invalid non-positive values clamp to the strictest
        # usable setting instead of producing an invalid docker argument.
        memory_limit=f"{max(1, int(config.sandbox.memory_limit_mb))}m",
        cpu_limit=str(max(1, int(config.sandbox.cpu_limit))),
        pids_limit=max(1, int(config.sandbox.process_limit)),
        # The area a prefetched environment is created in: sized by the
        # operator, and the one area that may execute code, because the
        # interpreter and the C extensions of the installed packages live there.
        venv_area=TmpfsArea(
            DEFAULT_VENV_AREA_PATH,
            size_mb=int(config.sandbox.prefetch_venv_mb),
            noexec=False,
        ),
    )


def build_executor(
    config: AutoFixConfig,
    prefetch: PrefetchedEnvironment | None = None,
) -> SandboxExecutor:
    """Build the executor for the configured runtime.

    Callers must run :func:`~autofix_os.sandbox.preflight.require_repair_sandbox`
    first: it is the fail-closed precondition check (Docker reachable, image
    present) that this factory relies on.

    A *prefetch* is the environment the operator resolved on the host and the
    judging run must use; the container mounts its wheelhouse read-only and
    installs from it without network.
    """
    if str(config.sandbox.runtime) == ProcessExecutor.runtime:
        return ProcessExecutor()
    return ContainerExecutor(
        ContainerSandboxBroker(
            image=config.sandbox.docker_image, policy=container_policy(config)
        ),
        prefetch=prefetch,
    )


def scanner_executor_for(config: AutoFixConfig) -> tuple[SandboxExecutor | None, str | None]:
    """The executor the scanner tools must run under, and why there is none.

    The trusted-local runtime has no executor: the host path *is* its
    documented behaviour, so ``(None, None)`` is returned. A container
    runtime is used when it can be honoured; when it cannot, the reason is
    returned so the caller can say so instead of pretending the tools ran
    under the isolation the operator asked for.

    The probe result is cached for a minute: asking the container runtime
    costs a ``docker info`` round trip, and a scan must not pay it on every
    run. A runtime that starts while the cache is warm is picked up when the
    entry expires.
    """
    if str(config.sandbox.runtime) == ProcessExecutor.runtime:
        return None, None
    probe = _cached_probe(config)
    if not probe.available:
        return None, probe.detail
    return build_executor(config), None


#: How long a container probe stays valid.
_PROBE_TTL_SECONDS = 60.0

#: Cached probes, keyed by (runtime, image).
_probe_cache: dict[tuple[str, str], tuple[float, ContainerProbe]] = {}


def _cached_probe(config: AutoFixConfig) -> ContainerProbe:
    """The container probe for *config*, cached for a short while."""
    key = (str(config.sandbox.runtime), str(config.sandbox.docker_image))
    now = time.monotonic()
    cached = _probe_cache.get(key)
    if cached is not None and now - cached[0] < _PROBE_TTL_SECONDS:
        return cached[1]
    probe = probe_container_sandbox(config)
    _probe_cache[key] = (now, probe)
    return probe
