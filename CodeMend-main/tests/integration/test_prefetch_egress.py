"""The resolution container's real egress, measured.

The docs used to claim that the resolution container "may reach the
configured package index and nothing else". That is not enforced by Docker: a
bridge network routes wherever the host routes, so the container can reach any
host the host can reach -- not only the index.

This file MEASURES that on the real container: a listener is opened on the
host, on a port that has nothing to do with any package index, and the
resolution container is asked to reach it. The measured result is asserted
below, together with the index itself (which it must be able to reach) and
the strict posture, where the same container reaches nothing.

It skips with an explicit reason when no daemon answers.
"""

from __future__ import annotations

import socket
from pathlib import Path

import pytest

from autofix_os.sandbox.container_broker import (
    ContainerPolicy,
    ContainerSandboxBroker,
)
from autofix_os.sandbox.prefetch import prefetch_policy

IMAGE = "autofix-sandbox:scanner-tools"


def _docker() -> str | None:
    import shutil

    return shutil.which("docker")


def _skip_reason() -> str:
    if _docker() is None:
        return (
            "the resolution container's egress is measured on a real container, "
            "and there is no docker CLI here"
        )
    broker = ContainerSandboxBroker(image=IMAGE)
    ready, detail = broker.runtime_ready()
    if not ready:
        return f"the container runtime is not usable here: {detail}"
    if not broker.image_present():
        return (
            f"the sandbox image {IMAGE} is not built here, so the resolution "
            "container cannot be measured: build it with: autofix sandbox build"
        )
    return ""


REASON = _skip_reason()

pytestmark = pytest.mark.skipif(bool(REASON), reason=REASON)


def _host_listener() -> tuple[socket.socket, str, int]:
    """A listener on the host that is NOT a package index."""
    server = socket.socket()
    server.bind(("0.0.0.0", 0))
    server.listen(1)
    host_ip = socket.gethostbyname(socket.gethostname())
    return server, host_ip, server.getsockname()[1]


def _try_to_reach(
    broker: ContainerSandboxBroker,
    policy: ContainerPolicy,
    host: str,
    port: int,
) -> str:
    """Run one container that tries to reach *host*:*port*; return its output."""
    probe = (
        "import socket\n"
        f"s=socket.create_connection(('{host}',{port}),5)\n"
        "print('CONNECTED')\n"
    )
    command = broker.build_docker_command(
        command=["python", "-c", probe],
        cwd=Path.cwd(),
        env_overrides={},
        writable=False,
        mounts=[],
        policy=policy,
        image=IMAGE,
    )
    returncode, output = broker.run_captured(command, timeout=180)
    return f"rc={returncode} {output.strip()[-200:]}"


def test_the_index_itself_is_reachable() -> None:
    """MEASURED: the container reaches the package index, as it must."""
    broker = ContainerSandboxBroker(image=IMAGE)
    probe = (
        "import socket\n"
        "s=socket.create_connection(('pypi.org',443),15)\n"
        "print('CONNECTED')\n"
    )
    command = broker.build_docker_command(
        command=["python", "-c", probe],
        cwd=Path.cwd(),
        env_overrides={},
        writable=False,
        mounts=[],
        policy=prefetch_policy("enabled"),
        image=IMAGE,
    )
    returncode, output = broker.run_captured(command, timeout=180)

    assert "CONNECTED" in output, f"rc={returncode} {output.strip()[-300:]}"


def test_the_bridge_container_reaches_more_than_the_index() -> None:
    """MEASURED: a bridge network does NOT restrict egress.

    The resolution container is given the policy the prefetch uses when
    ``sandbox.network = "enabled"``, and it reaches a listener on the host
    that is not the package index. So the honest statement is "the container
    may reach the index, and anything else the host can reach" -- what bounds
    it is the absence of credentials, the absence of host filesystem, the
    read-only non-root container, and the fact that it never executes
    repository code.
    """
    broker = ContainerSandboxBroker(image=IMAGE)
    server, host, port = _host_listener()
    try:
        outcome = _try_to_reach(broker, prefetch_policy("enabled"), host, port)
    finally:
        server.close()

    assert "CONNECTED" in outcome, outcome


def test_the_strict_posture_has_no_egress_at_all() -> None:
    """MEASURED: with no network the container reaches nothing."""
    broker = ContainerSandboxBroker(image=IMAGE)
    server, host, port = _host_listener()
    try:
        outcome = _try_to_reach(
            broker, ContainerPolicy(network_mode="none"), host, port
        )
    finally:
        server.close()

    assert "CONNECTED" not in outcome, outcome
