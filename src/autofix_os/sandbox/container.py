from autofix_os.sandbox.container_broker import *  # noqa
from autofix_os.sandbox.container_broker import ContainerSandboxBroker

SandboxBroker = ContainerSandboxBroker
DockerSandboxBroker = ContainerSandboxBroker
ContainerBroker = ContainerSandboxBroker
ContainerSandbox = ContainerSandboxBroker


def run_command(*args, **kwargs):
    return ContainerSandboxBroker().run_command(*args, **kwargs)
