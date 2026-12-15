"""The real container proof, through the CLI, on a host with a Docker daemon.

Without a daemon the proof cannot run, and the test is **skipped with the
reason** - never a silent pass. A skipped proof means the container path is
still unproven on this host, which is exactly what the operator needs to know.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from autofix_os.cli.main import app as APP
from autofix_os.sandbox.prove import (
    DEFAULT_IMAGE,
    IMAGE_CONTEXT,
    build_arg_for,
    load_pinned_versions,
)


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


def test_the_cli_proof_runs_the_suite_inside_the_container(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reason = _unusable_runtime()
    if reason is not None:
        pytest.skip(f"no usable Docker runtime: {reason}")

    repo = tmp_path / "repo"
    (repo / "tests").mkdir(parents=True)
    (repo / "tests" / "test_sample.py").write_text(
        "def test_ok():\n    assert True\n", encoding="utf-8"
    )
    data_dir = tmp_path / "data"
    config_dir = tmp_path / "config"
    data_dir.mkdir()
    config_dir.mkdir()
    monkeypatch.setenv("AUTOFIX_DATA_DIR", str(data_dir))
    monkeypatch.setenv("AUTOFIX_CONFIG_DIR", str(config_dir))

    context = Path(__file__).resolve().parents[2] / IMAGE_CONTEXT
    build_args: list[str] = []
    for tool, version in load_pinned_versions().items():
        build_args += ["--build-arg", f"{build_arg_for(tool)}={version}"]
    build = subprocess.run(
        [_docker(), "build", "-t", DEFAULT_IMAGE, *build_args, str(context)],
        capture_output=True,
        text=True,
        check=False,
    )
    if build.returncode != 0:
        pytest.skip(
            f"the sandbox image could not be built from {context}: {build.stderr[-500:]}"
        )

    result = CliRunner().invoke(APP, ["--json", "sandbox", "prove", "--repo", str(repo)])

    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["verdict"] == "proven"
    assert payload["runtime"] == "docker"
    assert payload["image"] == DEFAULT_IMAGE
