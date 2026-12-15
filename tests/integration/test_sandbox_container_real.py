"""The real container path: build the sandbox image and run repository code in it.

These tests need a Docker daemon. When none answers they are **skipped with
the reason**, never passed silently: a skipped container test must not be
mistaken for a verified isolation guarantee, and a missing image must not be
mistaken for a working one.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from autofix_os.sandbox.container_broker import ContainerSandboxBroker
from autofix_os.sandbox.executor import ContainerExecutor
from autofix_os.sandbox.prove import (
    DEFAULT_IMAGE,
    IMAGE_CONTEXT,
    build_arg_for,
    load_pinned_versions,
)

#: The image the operator is expected to build once (see the Dockerfile).
IMAGE = DEFAULT_IMAGE

#: The scanner tools the sandbox image must carry.
SCANNER_TOOLS = ("ruff", "mypy", "bandit", "detect-secrets", "pip-audit")

DOCKERFILE = Path(__file__).resolve().parents[2] / IMAGE_CONTEXT / "Dockerfile"


def _docker() -> str:
    return shutil.which("docker") or "docker"


def _unusable_runtime() -> str | None:
    """The reason the container path cannot be exercised, or ``None``."""
    if shutil.which("docker") is None:
        return "the docker CLI is not on PATH"
    try:
        probe = subprocess.run(
            [_docker(), "info"], capture_output=True, text=True, timeout=30, check=False
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return f"docker info failed: {exc}"
    if probe.returncode != 0:
        return "the docker daemon is not responding"
    return None


@pytest.fixture(scope="module")
def sandbox_image() -> str:
    """The built sandbox image, or an explicit skip."""
    reason = _unusable_runtime()
    if reason is not None:
        pytest.skip(f"no usable Docker runtime: {reason}")
    build_args: list[str] = []
    for tool, version in load_pinned_versions().items():
        build_args += ["--build-arg", f"{build_arg_for(tool)}={version}"]
    build = subprocess.run(
        [_docker(), "build", "-t", IMAGE, *build_args, str(DOCKERFILE.parent)],
        capture_output=True,
        text=True,
        check=False,
    )
    if build.returncode != 0:
        pytest.skip(
            "the sandbox image could not be built from "
            f"{DOCKERFILE}: {build.stderr[-500:]}"
        )
    return IMAGE


def test_the_sandbox_image_carries_the_scanner_tools(
    sandbox_image: str, tmp_path: Path
) -> None:
    """A tool that is not in the image cannot run - it must be visible as such."""
    executor = ContainerExecutor(ContainerSandboxBroker(image=sandbox_image))

    for tool in SCANNER_TOOLS:
        result = executor.run([tool, "--version"], tmp_path, 180)
        assert result.exit_code == 0, (
            f"{tool} is not usable inside the image: {result.stderr[-400:]}"
        )


def test_a_repository_test_suite_runs_inside_the_container(
    sandbox_image: str, tmp_path: Path
) -> None:
    """The suite that judges a patch runs in the container, not on the host."""
    repo = tmp_path / "repo"
    (repo / "tests").mkdir(parents=True)
    (repo / "tests" / "test_sample.py").write_text(
        "def test_sample():\n    assert True\n", encoding="utf-8"
    )
    executor = ContainerExecutor(ContainerSandboxBroker(image=sandbox_image))

    result = executor.run(["python", "-m", "pytest", "-q"], repo, 300, writable=True)

    assert result.exit_code == 0, result.stdout[-2000:] + result.stderr[-2000:]
    assert "1 passed" in result.stdout
