"""The container's writable areas are policy, not a hard-coded constant.

The scratch areas were a fixed 64 MB and ``noexec``, which makes a
prefetched virtualenv impossible: a venv needs more room, and ``noexec``
stops the interpreter (and the C extensions of the installed packages) from
running there.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from autofix_os.domain.errors import SandboxError
from autofix_os.sandbox.container_broker import (
    MINIMUM_VENV_SIZE_MB,
    ContainerPolicy,
    TmpfsArea,
    writable_area_problem,
    writable_area_summary,
)
from autofix_os.sandbox.prove import (
    BASE_IMAGE_ARG,
    load_pinned_versions,
    manifest_image,
    manifest_path,
)


def test_the_scratch_areas_keep_their_size_and_refuse_to_execute_code() -> None:
    policy = ContainerPolicy()

    for area in policy.tmpfs:
        assert area.size_mb == 64
        assert area.noexec is True
        assert "noexec" in area.docker_option()
        assert "size=64m" in area.docker_option()


def test_the_venv_area_is_writable_executable_and_sized() -> None:
    policy = ContainerPolicy()

    assert policy.venv_area is not None
    assert policy.venv_area.noexec is False
    assert policy.venv_area.size_mb == 256
    option = policy.venv_area.docker_option()
    assert "noexec" not in option
    assert "size=256m" in option


def test_the_docker_command_mounts_the_areas_with_their_sizes(tmp_path: Path) -> None:
    from autofix_os.sandbox.container_broker import ContainerSandboxBroker

    broker = ContainerSandboxBroker()
    cmd = broker.build_docker_command(
        command=["python", "-V"],
        cwd=tmp_path,
        env_overrides={},
        mounts=[],
        policy=ContainerPolicy(
            tmpfs=[TmpfsArea("/tmp", size_mb=128)],
            venv_area=TmpfsArea("/autofix-venv", size_mb=512, noexec=False),
        ),
    )

    assert "/tmp:rw,size=128m,noexec,nosuid" in cmd
    assert "/autofix-venv:rw,size=512m,nosuid" in cmd


def test_an_area_too_small_for_a_virtualenv_is_a_named_failure() -> None:
    policy = ContainerPolicy(
        venv_area=TmpfsArea("/autofix-venv", size_mb=8, noexec=False)
    )

    problem = writable_area_problem(policy)

    assert problem is not None
    assert "8" in problem
    assert str(MINIMUM_VENV_SIZE_MB) in problem
    assert "prefetch_venv_mb" in problem


def test_a_roomy_area_has_no_problem() -> None:
    policy = ContainerPolicy()

    assert writable_area_problem(policy) is None
    assert "64MB" in writable_area_summary(policy)
    assert "256MB" in writable_area_summary(policy)


def test_the_policy_refuses_to_start_the_container_when_the_area_is_too_small(
    tmp_path: Path,
) -> None:
    from autofix_os.sandbox.container_broker import ContainerSandboxBroker

    broker = ContainerSandboxBroker()
    with pytest.raises(SandboxError) as excinfo:
        broker.build_docker_command(
            command=["python", "-V"],
            cwd=tmp_path,
            env_overrides={},
            mounts=[],
            policy=ContainerPolicy(
                venv_area=TmpfsArea("/autofix-venv", size_mb=8, noexec=False)
            ),
        )

    assert "prefetch_venv_mb" in str(excinfo.value)


def test_the_manifest_names_the_target_python_and_the_base_image() -> None:
    image = manifest_image(manifest_path())

    assert image["base"]
    assert image["python"]


def test_the_base_image_travels_into_the_build() -> None:
    """The base image is pinned by the manifest, so the build takes it as an arg."""
    image = manifest_image(manifest_path())

    assert BASE_IMAGE_ARG == "BASE_IMAGE"
    assert image["base"]


def test_the_manifest_pins_the_tools_and_the_image_together() -> None:
    pinned = load_pinned_versions(manifest_path())

    assert "ruff" in pinned
    assert manifest_image(manifest_path())["python"]


def test_the_configured_venv_size_is_the_one_the_container_gets() -> None:
    """The operator's sandbox.prefetch_venv_mb must reach the container.

    Without this the container would mount the policy's default area (256 MB)
    and an operator who asked for more would silently get less.
    """
    from autofix_os.config.schema import AutoFixConfig
    from autofix_os.sandbox.executor import container_policy

    config = AutoFixConfig()
    config.sandbox.prefetch_venv_mb = 512

    policy = container_policy(config)

    assert policy.venv_area is not None
    assert policy.venv_area.size_mb == 512
    assert policy.venv_area.noexec is False


def test_the_doctor_row_and_the_container_agree_on_the_writable_areas() -> None:
    """The row the operator reads must describe the container that runs."""
    from autofix_os.cli.doctor import check_sandbox_writable_areas
    from autofix_os.config.schema import AutoFixConfig
    from autofix_os.sandbox.executor import container_policy

    config = AutoFixConfig()
    config.sandbox.prefetch_venv_mb = 512

    policy = container_policy(config)
    row = check_sandbox_writable_areas(config)

    assert row.status == "ok"
    assert "512MB" in row.message
    assert row.message == writable_area_summary(policy)
