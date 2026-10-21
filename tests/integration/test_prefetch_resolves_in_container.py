"""The prefetch resolves against the real index, inside the real container.

This is the proof that the host no longer fetches anything: the resolution
runs in a disposable container on this host, with the operator's index, a
scrubbed environment and no host filesystem except the wheelhouse. The wheels
that land in the wheelhouse are the ones the judging container will install
from, hash-locked.

It is skipped with an explicit reason when no daemon answers or the sandbox
image is not built.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from autofix_os.sandbox.container_broker import ContainerSandboxBroker
from autofix_os.sandbox.prefetch import (
    LOCK_FILE_NAME,
    MANIFEST_FILE_NAME,
    prefetch_dependencies,
)

IMAGE = "autofix-sandbox:scanner-tools"

#: A tiny, pure-Python wheel that every index carries.
PIN = "six==1.16.0"


def _docker() -> str | None:
    return shutil.which("docker")


def _image_present() -> bool:
    docker = _docker()
    if docker is None:
        return False
    probe = subprocess.run(
        [docker, "image", "inspect", IMAGE],
        capture_output=True,
        text=True,
        check=False,
    )
    return probe.returncode == 0


def _skip_reason() -> str:
    if _docker() is None:
        return "the prefetch resolves in a container, and there is no docker CLI here"
    if not _image_present():
        return f"the sandbox image {IMAGE} is not built on this host"
    broker = ContainerSandboxBroker(image=IMAGE)
    ready, detail = broker.runtime_ready()
    if not ready:
        return f"the container runtime is not usable here: {detail}"
    return ""


REASON = _skip_reason()

pytestmark = pytest.mark.skipif(bool(REASON), reason=REASON)


def test_the_container_resolves_the_wheels(tmp_path: Path) -> None:
    """The wheels come from the container, into the operator's wheelhouse."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "requirements.txt").write_text(f"{PIN}\n", encoding="utf-8")
    wheelhouse = tmp_path / "wheelhouse"
    wheelhouse.mkdir()
    # The container runs as an unprivileged user: the wheelhouse must be
    # writable by it.
    wheelhouse.chmod(0o777)

    result = prefetch_dependencies(
        repo,
        wheelhouse,
        platform="manylinux_2_17_x86_64",
        python_version="3.11",
        broker=ContainerSandboxBroker(image=IMAGE),
        image=IMAGE,
        network="enabled",
    )

    assert result.status == "resolved"
    assert result.resolved_on == "container"
    assert result.files, "the container must have fetched the wheel"

    # The lock names the pin with its hash: the container installs exactly
    # this file.
    lock = (wheelhouse / LOCK_FILE_NAME).read_text(encoding="utf-8")
    assert "six==1.16.0" in lock
    assert "--hash=sha256:" in lock

    # The manifest records where the resolution ran.
    manifest = json.loads(
        (wheelhouse / MANIFEST_FILE_NAME).read_text(encoding="utf-8")
    )
    assert manifest["resolved_on"] == "container"
    assert manifest["files"]
