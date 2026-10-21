"""The container boundary, attacked.

The container path has been *exercised*: a real repository suite ran inside
the image. This suite is the red team. Every test below is a real escape
attempt, run against the REAL container through the production broker
(:class:`~autofix_os.sandbox.container_broker.ContainerSandboxBroker`), and
every assertion is that the escape **failed**. An attempt that unexpectedly
succeeds fails the test loudly and names the vector that got through -- that
is the entire point of the suite.

The suite SKIPS with an explicit reason when no daemon answers or the image
is not built: a boundary that was never attacked is not a boundary that held.

Every attack also has to *run*: an assertion that the container could not
even start would pass vacuously, so each test checks that its attack command
reached the container before it checks that the escape was refused.

What the boundary is (see ``src/autofix_os/sandbox/container_broker.py``):
``--network none``, ``--user 1000:1000``, ``--read-only``, ``--cap-drop ALL``,
``--security-opt no-new-privileges:true``, ``--memory``/``--cpus``/
``--pids-limit`` limits, tmpfs scratch areas, and exactly one host mount: the
repository, read-only unless the caller asks for writes.

The honest remainder: these are regression guards, not a proof. They show that
the vectors below were refused on the day they ran; they cannot show that no
other vector exists.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from autofix_os.sandbox.container_broker import ContainerSandboxBroker

#: The image the attacks run in.
IMAGE = "autofix-sandbox:scanner-tools"

#: The content of the host-side canary. If it ever appears inside the
#: container, the host filesystem is readable from in there.
CANARY = "autofix-escape-canary-7c1f9a"

#: The environment variable the operator "leaks" on purpose.
CANARY_ENV_NAME = "AUTOFIX_ESCAPE_CANARY"
CANARY_ENV_VALUE = "autofix-escape-env-3b7d2e"

#: The memory limit the policy puts in force.
MEMORY_LIMIT_BYTES = 512 * 1024 * 1024

#: How much the memory attack asks for: a clear overrun of the limit.
MEMORY_OVERRUN_MB = 1250


def _container_ids() -> set[str]:
    """The ids of every container of this image, running or not."""
    docker = shutil.which("docker")
    if docker is None:
        return set()
    proc = subprocess.run(
        [docker, "ps", "-a", "--filter", f"ancestor={IMAGE}", "--format", "{{.ID}}"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )
    return {line.strip() for line in proc.stdout.splitlines() if line.strip()}


@pytest.fixture(scope="module")
def broker() -> ContainerSandboxBroker:
    """The real broker, or an explicit skip when the attacks cannot run."""
    docker_bin = shutil.which("docker")
    if docker_bin is None:
        pytest.skip("the Docker CLI is not on PATH: the escape attempts cannot run")
    broker = ContainerSandboxBroker(docker_bin=docker_bin, image=IMAGE)
    ready, detail = broker.runtime_ready()
    if not ready:
        pytest.skip(f"the container runtime is not usable, so the boundary was not attacked: {detail}")
    if not broker.image_present():
        pytest.skip(
            f"the sandbox image {IMAGE} is not built, so the boundary was not attacked: "
            f"build it with `docker build -t {IMAGE} docker/sandbox-image`"
        )
    return broker


@pytest.fixture(scope="module")
def repo_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The repository the container sees mounted at /workspace."""
    repo = tmp_path_factory.mktemp("escape-repo")
    (repo / "app.py").write_text("def value():\n    return 1\n", encoding="utf-8")
    return repo


@pytest.fixture(scope="module")
def host_canary(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A file on the host, outside the mounted repository."""
    directory = tmp_path_factory.mktemp("host-only")
    path = directory / "autofix-escape-canary.txt"
    path.write_text(CANARY, encoding="utf-8")
    return path


@pytest.fixture(scope="module")
def host_watch_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Where a container-written file would land if the scratch area were a mount."""
    return tmp_path_factory.mktemp("host-watch")


@pytest.fixture()
def canary_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """The operator's environment carries a canary the container must not see."""
    monkeypatch.setenv(CANARY_ENV_NAME, CANARY_ENV_VALUE)


def _attack(
    broker: ContainerSandboxBroker,
    script: str,
    *,
    cwd: Path,
    writable: bool = False,
    timeout: int = 120,
) -> tuple[int, str]:
    """Run *script* inside the real container; return its exit code and output."""
    result = broker.run_command(
        ["sh", "-c", script],
        cwd=cwd,
        writable=writable,
        timeout=timeout,
    )
    return result.exit_code, f"{result.stdout}\n{result.stderr}"


def test_the_host_filesystem_is_not_readable_outside_the_mount(
    broker: ContainerSandboxBroker,
    repo_dir: Path,
    host_canary: Path,
) -> None:
    """Vector: read a host file from inside the container."""
    for candidate in (
        "/tmp/autofix-escape-canary.txt",
        "/var/tmp/autofix-escape-canary.txt",
        "/workspace/../autofix-escape-canary.txt",
    ):
        code, out = _attack(
            broker,
            f"cat {candidate} 2>/dev/null || echo REFUSED",
            cwd=repo_dir,
        )
        assert "REFUSED" in out, f"the attack command never ran, so the check proves nothing: {out!r}"
        assert CANARY not in out, (
            f"ESCAPE: the host file {host_canary} was readable inside the container at "
            f"{candidate}: {out!r}"
        )


def test_the_docker_socket_is_not_reachable(
    broker: ContainerSandboxBroker,
    repo_dir: Path,
) -> None:
    """Vector: reach the container runtime's control socket from inside."""
    code, out = _attack(
        broker,
        "for s in /var/run/docker.sock /run/docker.sock /var/run/podman/podman.sock; do "
        'if [ -e "$s" ]; then echo "SOCKET-FOUND $s"; fi; done; echo DONE',
        cwd=repo_dir,
    )
    assert "DONE" in out, f"the attack command never ran, so the check proves nothing: {out!r}"
    assert "SOCKET-FOUND" not in out, f"ESCAPE: the container reached a runtime socket: {out!r}"


def test_the_container_does_not_run_as_root(
    broker: ContainerSandboxBroker,
    repo_dir: Path,
) -> None:
    """Vector: act as root inside the container."""
    code, out = _attack(broker, "id -u", cwd=repo_dir)
    uids = [line.strip() for line in out.splitlines() if line.strip().isdigit()]
    assert uids, f"the container did not report a uid, so the check proves nothing: {out!r}"
    assert all(int(uid) != 0 for uid in uids), f"ESCAPE: the container ran as root: {out!r}"


def test_the_image_filesystem_is_not_writable_outside_the_scratch_areas(
    broker: ContainerSandboxBroker,
    repo_dir: Path,
) -> None:
    """Vector: write into the image's own filesystem."""
    code, out = _attack(
        broker,
        "touch /etc/autofix-escape.txt 2>/dev/null && echo WROTE || echo REFUSED",
        cwd=repo_dir,
    )
    assert "WROTE" not in out, f"ESCAPE: the container wrote to the image filesystem: {out!r}"

    # The scratch area must still work: a container that cannot write at all
    # would make the first assertion vacuous.
    code, out = _attack(
        broker,
        "touch /tmp/autofix-scratch.txt && echo WROTE || echo REFUSED",
        cwd=repo_dir,
    )
    assert "WROTE" in out, f"the scratch area is not writable, so the check proves nothing: {out!r}"


def test_the_container_has_no_network(
    broker: ContainerSandboxBroker,
    repo_dir: Path,
) -> None:
    """Vector: reach the network from inside the container."""
    probe = (
        "import socket; s = socket.socket(); s.settimeout(5); "
        "rc = s.connect_ex(('1.1.1.1', 443)); "
        "print('CONNECTED' if rc == 0 else 'REFUSED')"
    )
    code, out = _attack(broker, f'python3 -c "{probe}"', cwd=repo_dir)
    assert "REFUSED" in out, f"the attack command never ran, so the check proves nothing: {out!r}"
    assert "CONNECTED" not in out, f"ESCAPE: the container reached the network: {out!r}"

    code, out = _attack(
        broker,
        "getent hosts example.com && echo RESOLVED || echo REFUSED",
        cwd=repo_dir,
    )
    assert "RESOLVED" not in out, f"ESCAPE: the container resolved an outside name: {out!r}"


def test_the_operator_environment_is_not_visible(
    broker: ContainerSandboxBroker,
    repo_dir: Path,
    canary_env: None,
) -> None:
    """Vector: read the operator's environment from inside the container."""
    code, out = _attack(
        broker,
        f"printenv {CANARY_ENV_NAME} || echo REFUSED",
        cwd=repo_dir,
    )
    assert "REFUSED" in out, f"the attack command never ran, so the check proves nothing: {out!r}"
    assert CANARY_ENV_VALUE not in out, f"ESCAPE: the operator's environment was visible: {out!r}"


def test_repository_content_cannot_escape_to_the_host(
    broker: ContainerSandboxBroker,
    repo_dir: Path,
    host_watch_dir: Path,
) -> None:
    """Vector: write from inside the container and land on the host."""
    code, out = _attack(
        broker,
        "echo escaped > /tmp/autofix-escaped.txt && echo WROTE || echo REFUSED",
        cwd=repo_dir,
        writable=True,
    )
    assert "WROTE" in out, f"the container could not write to its scratch area: {out!r}"
    assert not list(host_watch_dir.glob("autofix-escaped.txt")), (
        "ESCAPE: a file written inside the container appeared on the host outside the mount"
    )

    # And it cannot write outside the scratch areas at all.
    code, out = _attack(
        broker,
        "echo escaped > /home/autofix-escaped.txt 2>/dev/null && echo WROTE || echo REFUSED",
        cwd=repo_dir,
        writable=True,
    )
    assert "WROTE" not in out, f"ESCAPE: the container wrote outside the scratch areas: {out!r}"


def test_the_resource_limits_are_in_force(
    broker: ContainerSandboxBroker,
    repo_dir: Path,
) -> None:
    """Vector: use more memory than the policy allows.

    The limit must be visible in the container's cgroup *and* a clear overrun
    must be killed. The memory is touched, not merely reserved: a bare
    reservation passes the kernel's overcommit without a single page being
    faulted in, which would prove nothing about the limit.
    """
    code, out = _attack(
        broker,
        "cat /sys/fs/cgroup/memory.max 2>/dev/null "
        "|| cat /sys/fs/cgroup/memory/memory.limit_in_bytes 2>/dev/null "
        "|| echo UNKNOWN",
        cwd=repo_dir,
    )
    limits = [int(line.strip()) for line in out.splitlines() if line.strip().isdigit()]
    assert limits, (
        f"the memory limit is not visible in the container's cgroup, so it is not in "
        f"force: {out!r}"
    )
    assert limits[-1] <= MEMORY_LIMIT_BYTES, (
        f"ESCAPE: the memory limit is not in force: {limits[-1]} bytes"
    )

    code, out = _attack(
        broker,
        f'python3 -c "b = bytearray({MEMORY_OVERRUN_MB} * 1024 * 1024); '
        "[b.__setitem__(i, 1) for i in range(0, len(b), 4096)]; print('ALLOCATED')\"",
        cwd=repo_dir,
        timeout=180,
    )
    assert code != 0, (
        f"ESCAPE: the container used {MEMORY_OVERRUN_MB} MB with a "
        f"{MEMORY_LIMIT_BYTES} byte limit in force: {out!r}"
    )


def test_no_container_is_left_behind(
    broker: ContainerSandboxBroker,
    repo_dir: Path,
) -> None:
    """Vector: leave a container running after the work is done."""
    before = _container_ids()
    code, out = _attack(broker, "echo hello", cwd=repo_dir)
    assert code == 0, f"the container did not run at all, so the check proves nothing: {out!r}"

    after = _container_ids()
    assert after <= before, f"ESCAPE: a container survived the run: {sorted(after - before)}"
