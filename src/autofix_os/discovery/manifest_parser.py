"""Manifest parsing helpers (best-effort, never raises)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def parse_pyproject(path: Path) -> dict[str, Any]:
    try:
        import tomllib
    except Exception:  # pragma: no cover
        return {}
    try:
        with path.open("rb") as f:
            data = tomllib.load(f)
    except Exception:
        return {}
    return data


def parse_package_json(path: Path) -> dict[str, Any]:
    try:
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return {}
    if not isinstance(data, dict):
        return {}
    return data


def discover_test_commands(repo_path: Path) -> list[str]:
    """Best-effort detection of likely test commands (not executed)."""
    commands: list[str] = []
    pp = repo_path / "pyproject.toml"
    if pp.exists():
        data = parse_pyproject(pp)
        tool = data.get("tool", {}) if isinstance(data, dict) else {}
        pytest_cfg = tool.get("pytest", {}) if isinstance(tool, dict) else {}
        if pytest_cfg:
            commands.append("pytest")
        scripts = data.get("project", {}).get("scripts", {}) if isinstance(data, dict) else {}
        if isinstance(scripts, dict) and "test" in scripts:
            commands.append(scripts["test"])
    pkg = repo_path / "package.json"
    if pkg.exists():
        data = parse_package_json(pkg)
        scripts = data.get("scripts", {}) if isinstance(data, dict) else {}
        if isinstance(scripts, dict) and "test" in scripts:
            commands.append("npm test")
    # fallback
    if not commands and ((repo_path / "pytest.ini").exists() or (repo_path / "tests").is_dir()):
        commands.append("pytest")
    return commands