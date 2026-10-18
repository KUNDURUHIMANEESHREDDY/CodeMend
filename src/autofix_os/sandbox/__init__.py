"""Sandbox package."""

from autofix_os.sandbox.container_broker import (
    ContainerPolicy,
    ContainerSandboxBroker,
    ExecutionResult,
)

SandboxBroker = ContainerSandboxBroker
DockerSandboxBroker = ContainerSandboxBroker
ContainerBroker = ContainerSandboxBroker
ContainerSandbox = ContainerSandboxBroker


def run_command(*args, **kwargs) -> ExecutionResult:
    return ContainerSandboxBroker().run_command(*args, **kwargs)


def get_broker(**kwargs) -> ContainerSandboxBroker:
    return ContainerSandboxBroker(**kwargs)


__all__ = [
    "ContainerSandboxBroker",
    "ContainerPolicy",
    "ExecutionResult",
    "SandboxBroker",
    "DockerSandboxBroker",
    "ContainerBroker",
    "ContainerSandbox",
    "run_command",
    "get_broker",
]
