"""Repair sandbox preflight.

Repository tests are untrusted code. Repair and independent verification run
them through the executor seam (:mod:`autofix_os.sandbox.executor`); this module
is the fail-closed gate in front of that seam.

* ``docker`` is the default. It is accepted only when the container runtime is
  genuinely usable: the CLI resolves, the daemon answers, and the configured
  image is present. Otherwise repair refuses *before* creating a worktree or any
  other side effect, naming the missing precondition. It never silently
  downgrades to host execution.
* ``process`` is the explicit, documented trusted-local opt-in. Repository code
  runs on the host; it is not a hostile-code isolation boundary and is reported
  as such every time it is used.
"""

from __future__ import annotations

from dataclasses import dataclass

from autofix_os.config.schema import AutoFixConfig
from autofix_os.domain.errors import SandboxError
from autofix_os.sandbox.container_broker import ContainerSandboxBroker
from autofix_os.telemetry.logging import get_logger, sanitize_terminal_string

logger = get_logger("sandbox")

TRUSTED_PROCESS_RUNTIME = "process"
CONTAINER_RUNTIME = "docker"


@dataclass(frozen=True)
class ContainerProbe:
    """Result of checking whether the container runtime can be honoured."""

    available: bool
    detail: str

    @property
    def remediation(self) -> str:
        return (
            "Start Docker and ensure the configured sandbox image is present, or -- for a "
            "trusted local repository only -- explicitly set sandbox.runtime = "
            f'"{TRUSTED_PROCESS_RUNTIME}" and accept host execution.'
        )


def probe_docker_runtime(config: AutoFixConfig) -> ContainerProbe:
    """Check the docker CLI and the daemon, without requiring an image.

    This is the part of the preflight that decides whether *any* container
    work is possible. The image is checked separately, because building the
    image is exactly what an operator does when it is missing.
    """
    broker = ContainerSandboxBroker(image=config.sandbox.docker_image)
    ready, detail = broker.runtime_ready()
    return ContainerProbe(ready, detail)


def probe_container_sandbox(config: AutoFixConfig) -> ContainerProbe:
    """Check the docker runtime prerequisites without running repository code."""
    runtime = probe_docker_runtime(config)
    if not runtime.available:
        return runtime
    # The image that will actually run the repository's code: the derived one
    # when the operator configured it (it carries this repository's
    # dependencies too), otherwise the base image.
    image = config.sandbox.derived_image or config.sandbox.docker_image
    broker = ContainerSandboxBroker(image=image)
    if not broker.image_present():
        return ContainerProbe(
            False,
            f"The configured sandbox image '{broker.image}' is not present locally "
            "(pull or build it first).",
        )
    return ContainerProbe(True, f"Docker runtime ready (image={broker.image}).")


def require_repair_sandbox(config: AutoFixConfig) -> str:
    """Return the active runtime or raise when repair would be unsafe.

    ``process`` is an explicit, documented opt-in for trusted local code. Any
    other value must be backed by a usable container runtime; a partial
    environment is refused rather than silently executing on the host.
    """
    runtime = str(config.sandbox.runtime)
    if runtime == TRUSTED_PROCESS_RUNTIME:
        logger.warning(
            "Repair is using the explicit process runtime: repository tests run on "
            "the host. This is not hostile-code isolation; use only for trusted repos."
        )
        return runtime
    probe = probe_container_sandbox(config)
    if probe.available:
        logger.info("Repair is using the container sandbox: %s", probe.detail)
        return runtime
    raise SandboxError(
        "Repair refused: repository tests and patch tools would have to execute on "
        f"the host because the configured runtime {runtime!r} is not usable. "
        f"{sanitize_terminal_string(probe.detail)} {probe.remediation}"
    )
