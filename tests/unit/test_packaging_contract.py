"""Packaging contract for the supported terminal-first distribution."""

from __future__ import annotations

import tomllib
from pathlib import Path


def _distribution_name(requirement: str) -> str:
    """Return the normalized distribution name before extras and version markers."""
    return requirement.split("[", 1)[0].split(";", 1)[0].split("<", 1)[0].split(">", 1)[0].split("=", 1)[0].strip().lower().replace("_", "-")


def test_legacy_web_frameworks_are_optional_for_cli_installations() -> None:
    project = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))["project"]
    runtime = {_distribution_name(item) for item in project["dependencies"]}
    extras = project["optional-dependencies"]
    legacy_web = {_distribution_name(item) for item in extras["legacy-web"]}
    development = {_distribution_name(item) for item in extras["dev"]}

    assert "fastapi" not in runtime
    assert "uvicorn" not in runtime
    assert {"fastapi", "uvicorn"} <= legacy_web
    # The full test suite still imports the unsupported legacy API/dashboard.
    assert {"fastapi", "uvicorn"} <= development

def test_runtime_lockfile_excludes_unsupported_legacy_web_stack() -> None:
    lock_lines = Path("lockfile").read_text(encoding="utf-8").splitlines()
    locked = {
        line.strip().split("==", 1)[0].lower().replace("_", "-")
        for line in lock_lines
        if line.strip() and not line.lstrip().startswith("#") and "==" in line
    }

    legacy_web_runtime = {"fastapi", "uvicorn", "starlette", "httptools", "watchfiles", "websockets"}
    assert not (legacy_web_runtime & locked), (
        "the hash-locked CLI runtime still contains unsupported legacy web packages: "
        + ", ".join(sorted(legacy_web_runtime & locked))
        + "; regenerate lockfile from pyproject.toml after moving these packages to optional extras"
    )
