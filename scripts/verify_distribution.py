#!/usr/bin/env python3
"""Validate built sdist/wheel artifacts and optionally smoke-test a clean install.

Stdlib-only so it can run in a release job before any project dependency is
installed. Exits non-zero with actionable diagnostics when an artifact drifts
from the terminal-first packaging contract in ``pyproject.toml``.
"""

from __future__ import annotations

import argparse
import email
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import venv
import zipfile
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover - the project requires Python >= 3.11
    raise SystemExit("verify_distribution.py requires Python >= 3.11")

_FORBIDDEN_RUNTIME = {"fastapi", "uvicorn", "starlette", "httptools", "watchfiles", "websockets"}
_ENTRY_POINTS = {"codemend", "autofix", "repofix"}


def _distribution_name(requirement: str) -> str:
    return (
        requirement.split("[", 1)[0]
        .split(";", 1)[0]
        .split("<", 1)[0]
        .split(">", 1)[0]
        .split("=", 1)[0]
        .strip()
        .lower()
        .replace("_", "-")
    )


def _project_metadata(project_root: Path) -> tuple[str, str]:
    data = tomllib.loads((project_root / "pyproject.toml").read_text(encoding="utf-8"))
    project = data["project"]
    return str(project["name"]), str(project["version"])


def _check_wheel(wheel: Path, name: str, version: str) -> list[str]:
    errors: list[str] = []
    expected_dist_info = f"{name.replace('-', '_')}-{version}.dist-info"
    with zipfile.ZipFile(wheel) as archive:
        names = set(archive.namelist())
        required = {
            "autofix_os/__init__.py",
            "autofix_os/cli/main.py",
            f"{expected_dist_info}/METADATA",
            f"{expected_dist_info}/WHEEL",
            f"{expected_dist_info}/entry_points.txt",
        }
        missing = sorted(required - names)
        if missing:
            errors.append(f"wheel is missing required files: {', '.join(missing)}")
        license_names = {f"{expected_dist_info}/licenses/LICENSE", "LICENSE"}
        if not (license_names & names):
            errors.append("wheel is missing the LICENSE file")
        if any(entry.startswith("tests/") for entry in names):
            errors.append("wheel unexpectedly ships tests/")
        if f"{expected_dist_info}/METADATA" not in names:
            return errors
        metadata = email.message_from_bytes(
            archive.read(f"{expected_dist_info}/METADATA")
        )
        if metadata.get("Name", "").lower() != name.lower():
            errors.append(f"wheel metadata Name is {metadata.get('Name')!r}, expected {name!r}")
        if metadata.get("Version") != version:
            errors.append(
                f"wheel metadata Version is {metadata.get('Version')!r}, expected {version!r}"
            )
        requires_python = metadata.get("Requires-Python", "")
        if "3.11" not in requires_python:
            errors.append(f"wheel Requires-Python={requires_python!r} does not require >=3.11")
        requires = metadata.get_all("Requires-Dist") or []
        runtime = {
            _distribution_name(item)
            for item in requires
            if "extra ==" not in item and "extra==" not in item
        }
        leaked = sorted(runtime & _FORBIDDEN_RUNTIME)
        if leaked:
            errors.append(f"wheel runtime dependencies include legacy web stack: {', '.join(leaked)}")
        if f"{expected_dist_info}/entry_points.txt" in names:
            entry_points = archive.read(f"{expected_dist_info}/entry_points.txt").decode("utf-8")
            for command in sorted(_ENTRY_POINTS):
                if not re.search(rf"(?m)^{re.escape(command)}\s*=", entry_points):
                    errors.append(f"wheel entry_points.txt is missing the {command!r} script")
    return errors


def _check_sdist(sdist: Path, name: str, version: str) -> list[str]:
    errors: list[str] = []
    root = f"{name.replace('-', '_')}-{version}"
    with tarfile.open(sdist, "r:*") as archive:
        names = set(archive.getnames())
        required = {
            f"{root}/pyproject.toml",
            f"{root}/README.md",
            f"{root}/LICENSE",
            f"{root}/src/autofix_os/__init__.py",
            f"{root}/src/autofix_os/cli/main.py",
        }
        missing = sorted(required - names)
        if missing:
            errors.append(f"sdist is missing required files: {', '.join(missing)}")
    return errors


def verify_distribution(dist_dir: Path, project_root: Path = Path(".")) -> list[str]:
    name, version = _project_metadata(project_root)
    errors: list[str] = []
    if not dist_dir.is_dir():
        return [f"dist directory not found: {dist_dir}"]
    wheels = sorted(dist_dir.glob("*.whl"))
    sdists = sorted(dist_dir.glob("*.tar.gz"))
    if len(wheels) != 1:
        errors.append(f"expected exactly one wheel in {dist_dir}, found {len(wheels)}")
    if len(sdists) != 1:
        errors.append(f"expected exactly one sdist in {dist_dir}, found {len(sdists)}")
    if len(wheels) == 1:
        if wheels[0].name != f"{name.replace('-', '_')}-{version}-py3-none-any.whl":
            errors.append(f"unexpected wheel filename: {wheels[0].name}")
        errors.extend(_check_wheel(wheels[0], name, version))
    if len(sdists) == 1:
        errors.extend(_check_sdist(sdists[0], name, version))
    return errors


def _clean_install_smoke(wheel: Path, name: str, version: str) -> list[str]:
    errors: list[str] = []
    with tempfile.TemporaryDirectory(prefix="codemend-dist-smoke-") as directory:
        env_dir = Path(directory) / "venv"
        venv.EnvBuilder(with_pip=True, clear=True).create(env_dir)
        scripts = env_dir / ("Scripts" if sys.platform == "win32" else "bin")
        python = scripts / ("python.exe" if sys.platform == "win32" else "python")
        install = subprocess.run(
            [str(python), "-m", "pip", "install", "--disable-pip-version-check", str(wheel)],
            capture_output=True,
            text=True,
            check=False,
        )
        if install.returncode != 0:
            return [f"clean install of {wheel.name} failed: {install.stderr.strip()[-2000:]}"]
        command = scripts / ("codemend.exe" if sys.platform == "win32" else "codemend")
        if not command.exists():
            # Some POSIX venvs only create the non-versioned script name.
            command = scripts / "codemend"
        version_run = subprocess.run(
            [str(command), "version"], capture_output=True, text=True, check=False
        )
        if version_run.returncode != 0 or version not in version_run.stdout:
            errors.append(
                f"installed codemend version failed (rc={version_run.returncode}): "
                f"{version_run.stdout.strip()} {version_run.stderr.strip()}"
            )
        help_run = subprocess.run(
            [str(command), "--help"], capture_output=True, text=True, check=False
        )
        if help_run.returncode != 0:
            errors.append(f"installed codemend --help failed (rc={help_run.returncode})")
        uninstall = subprocess.run(
            [str(python), "-m", "pip", "uninstall", "--disable-pip-version-check", "-y", name],
            capture_output=True,
            text=True,
            check=False,
        )
        if uninstall.returncode != 0:
            errors.append(
                f"clean uninstall of {name} failed: {uninstall.stderr.strip()[-2000:]}"
            )
        elif command.exists():
            errors.append(f"codemend console script still exists after uninstall: {command}")
        else:
            import_check = subprocess.run(
                [str(python), "-c", "import autofix_os"],
                capture_output=True,
                text=True,
                check=False,
            )
            if import_check.returncode == 0:
                errors.append("autofix_os still imports after uninstall")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, default=Path("dist"))
    parser.add_argument("--project-root", type=Path, default=Path("."))
    parser.add_argument(
        "--smoke-install",
        action="store_true",
        help="install the wheel into a fresh venv and run codemend version/--help",
    )
    args = parser.parse_args()
    errors = verify_distribution(args.dist, args.project_root)
    if not errors and args.smoke_install:
        name, version = _project_metadata(args.project_root)
        wheel = next(args.dist.glob("*.whl"))
        errors.extend(_clean_install_smoke(wheel, name, version))
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    wheel = next(args.dist.glob("*.whl"))
    sdist = next(args.dist.glob("*.tar.gz"))
    print(f"distribution OK: {wheel.name}, {sdist.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
