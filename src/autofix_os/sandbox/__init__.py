"""Sandbox package: container-backed command execution for the repair path.

``preflight`` decides whether the configured runtime can be honoured,
``executor`` routes every repository-controlled command through it, and
``container_broker`` implements the container runtime itself.
"""

from typing import Any

from autofix_os.sandbox.container_broker import (
    ContainerPolicy,
    ContainerSandboxBroker,
)
from autofix_os.sandbox.executor import (
    ContainerExecutor,
    ProcessExecutor,
    SandboxExecutor,
    build_executor,
)
from autofix_os.sandbox.preflight import (
    ContainerProbe,
    probe_container_sandbox,
    require_repair_sandbox,
)
from autofix_os.scanners.broker import ExecutionResult

# Alternate historical names for the container broker.
SandboxBroker = ContainerSandboxBroker
DockerSandboxBroker = ContainerSandboxBroker
ContainerBroker = ContainerSandboxBroker
ContainerSandbox = ContainerSandboxBroker


def run_command(*args: Any, **kwargs: Any) -> ExecutionResult:
    """Run a command through a freshly constructed default container broker."""
    return ContainerSandboxBroker().run_command(*args, **kwargs)


def get_broker(**kwargs: Any) -> ContainerSandboxBroker:
    """Construct a container broker from the given keyword arguments."""
    return ContainerSandboxBroker(**kwargs)


__all__ = [
    "ContainerSandboxBroker",
    "ContainerPolicy",
    "ContainerExecutor",
    "ProcessExecutor",
    "SandboxExecutor",
    "ContainerProbe",
    "ExecutionResult",
    "SandboxBroker",
    "DockerSandboxBroker",
    "ContainerBroker",
    "ContainerSandbox",
    "build_executor",
    "probe_container_sandbox",
    "require_repair_sandbox",
    "run_command",
    "get_broker",
]
