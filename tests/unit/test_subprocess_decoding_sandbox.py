"""Captured subprocess output must survive a byte the locale cannot decode.

The output of a build or a version probe can contain any byte. Decoding it
with the locale encoding (cp1252 on a Windows host) kills the reader thread
inside ``subprocess``: the exception never reaches the caller, the captured
output is silently truncated, and the caller can act on half the truth - a
build that reported "Built sandbox image: ..." while its log was lost.
"""

from __future__ import annotations

import sys
from pathlib import Path

from autofix_os.sandbox.container_broker import ContainerSandboxBroker


def _child_that_writes_a_bad_byte_and_a_readable_line() -> list[str]:
    return [
        sys.executable,
        "-c",
        "import sys; sys.stdout.buffer.write(b'\\x81\\xff\\n'); "
        "sys.stdout.write('readable line\\n'); sys.stdout.flush()",
    ]


def test_a_child_that_writes_an_undecodable_byte_does_not_crash_the_parent() -> None:
    broker = ContainerSandboxBroker()

    returncode, output = broker.run_captured(
        _child_that_writes_a_bad_byte_and_a_readable_line(), timeout=60
    )

    assert returncode == 0, output
    # One bad byte must not swallow the readable output around it.
    assert "readable line" in output


def test_the_captured_log_is_bounded() -> None:
    """A huge log must not reach the caller (or a report)."""
    broker = ContainerSandboxBroker()

    returncode, output = broker.run_captured(
        [sys.executable, "-c", "print('x' * 200000)"], timeout=60, tail_chars=500
    )

    assert returncode == 0
    assert len(output) <= 500


def test_a_build_whose_image_does_not_appear_is_a_failure(monkeypatch) -> None:
    """A build that reported success but left no image is not a success."""
    broker = ContainerSandboxBroker()
    monkeypatch.setattr(
        broker, "run_captured", lambda *args, **kwargs: (0, "Successfully built abc123")
    )
    monkeypatch.setattr(broker, "image_present", lambda image=None: False)

    returncode, output = broker.build_image(context=Path("."), image="autofix-sandbox:test")

    assert returncode != 0
    assert "not present" in output


def test_the_container_does_not_receive_the_host_path(
    monkeypatch, tmp_path: Path
) -> None:
    """The host PATH must not be pushed into the container.

    On Windows the host PATH overrides the image's own PATH, so ``python``
    is not resolvable inside the container and every run fails with exit
    127. It also leaks the operator's directory layout into the container.
    """
    monkeypatch.setenv("PATH", "/host/bin:/host/other")
    monkeypatch.setenv("LANG", "C.UTF-8")
    broker = ContainerSandboxBroker()

    cmd = broker.build_docker_command(
        command=["python", "-m", "pytest", "-q"],
        cwd=tmp_path,
        env_overrides={},
        mounts=[],
    )

    assert not any(part.startswith("PATH=") for part in cmd), cmd
    # The other allow-listed variables still reach the container.
    assert "LANG=C.UTF-8" in cmd
    assert any(part.startswith("NO_PROXY=") for part in cmd), cmd
