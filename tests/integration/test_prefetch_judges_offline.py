"""The prefetched environment judges a repository offline, inside the container.

The container denies network egress: the judging run must install the
repository's dependencies from the wheelhouse the host prefetch produced, with
``--no-index --require-hashes``, and run the suite from that interpreter.
This test proves the whole chain on a real container: the wheelhouse is
mounted read-only, the virtualenv is created on a writable mount, the install
never reaches the network, and the repository's own code runs from the
prefetched interpreter.

The project below is the *test's own*: the host build it needs is the test
fixture's, never a repository's build backend.

It is skipped when Docker or the sandbox image is not available.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from autofix_os.config.schema import AutoFixConfig
from autofix_os.sandbox.executor import build_executor
from autofix_os.sandbox.prefetch import (
    LOCK_FILE_NAME,
    PrefetchedEnvironment,
    RequirementPin,
    write_lock,
)

IMAGE = "autofix-sandbox:scanner-tools"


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


pytestmark = pytest.mark.skipif(
    _docker() is None or not _image_present(),
    reason="the prefetched environment is judged inside the container",
)


def _project(root: Path) -> Path:
    """The test's own tiny project: the sandbox image does not carry it."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "pyproject.toml").write_text(
        "[build-system]\n"
        'requires = ["setuptools"]\n'
        'build-backend = "setuptools.build_meta"\n'
        "\n"
        "[project]\n"
        'name = "prefetched-demo"\n'
        'version = "0.1.0"\n'
        "\n"
        "[tool.setuptools]\n"
        'py-modules = ["demo"]\n',
        encoding="utf-8",
    )
    (root / "demo.py").write_text("VALUE = 42\n", encoding="utf-8")
    return root


def _wheelhouse(project: Path, wheelhouse: Path) -> tuple[str, ...]:
    """Build the wheelhouse, and the hash-locked file the container installs."""
    wheelhouse.mkdir(parents=True, exist_ok=True)
    built = subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "wheel",
            "--no-deps",
            "--no-build-isolation",
            "--wheel-dir",
            str(wheelhouse),
            str(project),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert built.returncode == 0, built.stdout + built.stderr
    wheels = tuple(sorted(wheelhouse.glob("*.whl")))
    assert wheels, "the host must produce the wheel"
    write_lock(
        wheelhouse,
        (RequirementPin(name="prefetched-demo", version="0.1.0"),),
        wheels,
    )
    return tuple(wheel.name for wheel in wheels)


def test_the_prefetched_environment_runs_the_code_offline(tmp_path: Path) -> None:
    """The wheelhouse is installed with no network, and the venv runs the code."""
    project = _project(tmp_path / "project")
    wheelhouse = tmp_path / "wheelhouse"
    files = _wheelhouse(project, wheelhouse)

    environment = PrefetchedEnvironment(
        wheelhouse=wheelhouse,
        source="pyproject.toml",
        lock_name=LOCK_FILE_NAME,
        venv_root=tmp_path / "venv-root",
    )
    # The install never reaches an index and only accepts the exact files the
    # host resolved.
    argv = environment.install_argv()
    assert "--no-index" in argv
    assert "--require-hashes" in argv
    assert argv[-1] == f"/autofix-wheelhouse/{LOCK_FILE_NAME}"

    config = AutoFixConfig()
    config.sandbox.docker_image = IMAGE
    executor = build_executor(config, prefetch=environment)

    executor.prepare_prefetched_environment(environment, project)

    result = executor.run(
        [environment.interpreter, "-c", "import demo; print(demo.VALUE)"],
        cwd=project,
        timeout=600,
        writable=True,
    )

    assert result.exit_code == 0, result.stdout + result.stderr
    assert "42" in result.stdout
    assert files


def test_the_report_names_the_environment_the_suite_ran_in(tmp_path: Path) -> None:
    """A repair certified in a prefetched environment says so."""
    from autofix_os.verification.engine import VerificationEngine

    config = AutoFixConfig()
    config.sandbox.prefetch_dependencies = True
    engine = VerificationEngine(config, tmp_path / "artifacts", tmp_path / "worktrees")

    # Nothing prefetched yet: the report must not claim a prefetched
    # environment that does not exist.
    assert "prefetched" not in engine._runtime_note()
    assert "image default environment" in engine._runtime_note()


def test_the_host_runtime_refuses_to_pretend(tmp_path: Path) -> None:
    """The trusted-local runtime says it cannot build one."""
    from autofix_os.sandbox.executor import ProcessExecutor

    environment = PrefetchedEnvironment(
        wheelhouse=tmp_path / "wheelhouse",
        source="requirements.txt",
        venv_root=tmp_path / "venv",
    )
    with pytest.raises(Exception) as excinfo:
        ProcessExecutor().prepare_prefetched_environment(environment, tmp_path)

    message = str(excinfo.value).lower()
    assert "host" in message or "process" in message
