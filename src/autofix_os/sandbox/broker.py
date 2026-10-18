"""Sandbox broker (container-backed). Alias for container_broker."""

from autofix_os.sandbox.container_broker import *  # noqa: F401,F403
from autofix_os.sandbox.container_broker import (
    ContainerSandboxBroker,
)

# Common names
SandboxBroker = ContainerSandboxBroker
DockerSandboxBroker = ContainerSandboxBroker
ContainerBroker = ContainerSandboxBroker


def run_command(*args, **kwargs):
    """Module-level helper using a default broker."""
    return ContainerSandboxBroker().run_command(*args, **kwargs)
