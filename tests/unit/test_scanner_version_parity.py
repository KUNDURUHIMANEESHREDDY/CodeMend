"""The host and the sandbox image must run the same scanner versions.

A tool version is part of the tool's behaviour: the same repository scanned
by ruff 0.17.0 and by ruff 0.17.1 produced a different finding set. The
versions therefore live in ONE manifest, the image is pinned to it, the build
verifies the image against it, and ``doctor`` compares the host against it.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from autofix_os.domain.errors import ConfigurationError
from autofix_os.sandbox.prove import (
    build_sandbox_image,
    compare_tool_version,
    load_pinned_versions,
    manifest_path,
    parse_tool_version,
    verify_image_versions,
)
from autofix_os.scanners.broker import ExecutionResult

MANIFEST = """
[tools]
ruff = "0.17.0"
mypy = "2.4.0"
"""


def test_the_manifest_pins_the_validated_matrix_tools() -> None:
    """The manifest is the single source of truth for the tool versions."""
    pinned = load_pinned_versions(manifest_path())

    for tool in ("ruff", "mypy", "bandit", "detect-secrets", "pip-audit"):
        assert tool in pinned, tool
        assert pinned[tool], tool


def test_a_malformed_manifest_is_a_named_configuration_error(tmp_path: Path) -> None:
    broken = tmp_path / "scanner-versions.toml"
    broken.write_text("[tools\nruff = ", encoding="utf-8")

    with pytest.raises(ConfigurationError) as excinfo:
        load_pinned_versions(broken)

    assert "scanner-versions.toml" in str(excinfo.value)


def test_a_manifest_entry_without_a_version_is_a_configuration_error(
    tmp_path: Path,
) -> None:
    broken = tmp_path / "scanner-versions.toml"
    broken.write_text('[tools]\nruff = ""\n', encoding="utf-8")

    with pytest.raises(ConfigurationError):
        load_pinned_versions(broken)


def test_a_missing_manifest_is_a_configuration_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError):
        load_pinned_versions(tmp_path / "absent.toml")


def test_the_version_is_read_from_the_tool_output() -> None:
    assert parse_tool_version("ruff 0.17.0") == "0.17.0"
    assert parse_tool_version("mypy 2.4.0 (compiled: yes)") == "2.4.0"
    assert parse_tool_version("detect-secrets 1.5.0") == "1.5.0"
    assert parse_tool_version("") is None


def test_a_tool_that_is_not_pinned_is_unpinned_not_mismatched() -> None:
    assert compare_tool_version("1.0.0", None) == "unpinned"
    assert compare_tool_version("0.17.0", "0.17.0") == "match"
    assert compare_tool_version("0.17.1", "0.17.0") == "mismatch"


def test_the_image_is_verified_against_the_manifest(monkeypatch) -> None:
    """An image that is not the one the manifest describes is a failure."""
    import autofix_os.sandbox.prove as prove_module

    monkeypatch.setattr(
        prove_module,
        "image_tool_versions",
        lambda image, tools: {"ruff": "0.17.1", "mypy": "2.4.0"},
    )

    mismatches = verify_image_versions("autofix-sandbox:test", {"ruff": "0.17.0", "mypy": "2.4.0"})

    assert mismatches
    assert "ruff" in mismatches[0]
    assert "0.17.1" in mismatches[0]
    assert "0.17.0" in mismatches[0]


def test_a_build_whose_image_does_not_match_is_a_named_failure(
    monkeypatch, tmp_path: Path
) -> None:
    """`autofix sandbox build` must never report an image it did not build."""
    import autofix_os.sandbox.prove as prove_module
    from autofix_os.domain.errors import SandboxError

    class _FakeBroker:
        image = "autofix-sandbox:test"
        docker_bin = "docker"

        def binary_available(self) -> bool:
            return True

        def is_available(self) -> bool:
            return True

        def runtime_ready(self) -> tuple[bool, str]:
            return True, "Docker runtime ready."

        def build_image(self, *args, **kwargs) -> tuple[int, str]:
            return 0, "Successfully built"

        def run_command(self, command, cwd, timeout=None, **kwargs):
            return ExecutionResult(
                exit_code=0,
                stdout="Python 3.11.9",
                stderr="",
                timed_out=False,
                duration_seconds=0.0,
                command=list(command),
            )

    monkeypatch.setattr(prove_module, "ContainerSandboxBroker", lambda *a, **k: _FakeBroker())
    monkeypatch.setattr(
        prove_module,
        "image_tool_versions",
        lambda image, tools: {"ruff": "9.9.9"},
    )
    monkeypatch.setattr(prove_module, "load_pinned_versions", lambda path=None: {"ruff": "0.17.0"})
    monkeypatch.setattr(
        prove_module, "manifest_image", lambda path=None: {"base": "python:3.11-slim", "python": "3.11"}
    )

    with pytest.raises(SandboxError) as excinfo:
        build_sandbox_image(image="autofix-sandbox:test")

    assert "0.17.0" in str(excinfo.value) or "ruff" in str(excinfo.value)


def test_the_dockerfile_installs_the_pinned_versions() -> None:
    """The image must install the versions the manifest names, not 'latest'."""
    dockerfile = (
        Path(__file__).resolve().parents[2] / "docker" / "sandbox-image" / "Dockerfile"
    ).read_text(encoding="utf-8")

    assert "latest" not in dockerfile
    pinned = load_pinned_versions(manifest_path())
    for tool, _version in pinned.items():
        assert f"{tool}==${{{tool.upper().replace('-', '_')}_VERSION}}" in dockerfile, tool


def test_the_doctor_warns_about_a_host_version_mismatch(monkeypatch) -> None:
    """A mismatch names the tool, both versions and the command that fixes it."""
    import autofix_os.cli.doctor as doctor_module

    monkeypatch.setattr(
        doctor_module, "_resolved_version", lambda binary, args: "ruff 0.17.1"
    )

    rows = doctor_module.check_scanner_version_parity()
    ruff_rows = [row for row in rows if "ruff" in row.name]

    assert ruff_rows
    row = ruff_rows[0]
    assert row.status == "warning"
    assert "0.17.1" in row.message
    assert "0.17.0" in row.message
    assert "pip install ruff==0.17.0" in (row.remediation or "")


def test_the_doctor_is_quiet_when_the_host_matches(monkeypatch) -> None:
    """No mismatch: the parity check adds no noise."""
    import autofix_os.cli.doctor as doctor_module
    import autofix_os.sandbox.prove as prove_module

    monkeypatch.setattr(
        prove_module, "load_pinned_versions", lambda path=None: {"ruff": "0.17.0"}
    )
    monkeypatch.setattr(
        doctor_module, "_resolved_version", lambda binary, args: "ruff 0.17.0"
    )

    assert doctor_module.check_scanner_version_parity() == []
