"""Tests for the stdlib-only distribution verifier used by release jobs."""

from __future__ import annotations

import io
import tarfile
import zipfile
from pathlib import Path

from scripts import verify_distribution as vd

NAME = "codemend"
VERSION = "0.1.0"
DEFAULT_METADATA = (
    "Metadata-Version: 2.4\n"
    f"Name: {NAME}\nVersion: {VERSION}\n"
    "Requires-Python: >=3.11\n"
    "Requires-Dist: typer>=0.12\n"
)
DEFAULT_ENTRY_POINTS = (
    "[console_scripts]\n"
    "codemend = autofix_os.cli.main:main\n"
    "autofix = autofix_os.cli.main:main\n"
    "repofix = autofix_os.cli.main:main\n"
)


def _write_sdist(dist: Path, *, include_license: bool = True) -> Path:
    root = f"{NAME}-{VERSION}"
    sdist = dist / f"{NAME}-{VERSION}.tar.gz"
    files = {
        "pyproject.toml": f'[project]\nname = "{NAME}"\nversion = "{VERSION}"\n'.encode(),
        "README.md": b"# readme\n",
        "src/autofix_os/__init__.py": b"",
        "src/autofix_os/cli/main.py": b"",
    }
    if include_license:
        files["LICENSE"] = b"MIT\n"
    with tarfile.open(sdist, "w:gz") as archive:
        for relative, content in files.items():
            entry = tarfile.TarInfo(f"{root}/{relative}")
            entry.size = len(content)
            archive.addfile(entry, io.BytesIO(content))
    return sdist


def _make_dist(
    tmp_path: Path,
    *,
    metadata: str = DEFAULT_METADATA,
    entry_points: str = DEFAULT_ENTRY_POINTS,
    include_license: bool = True,
) -> Path:
    dist = tmp_path / "dist"
    dist.mkdir()
    info = f"{NAME}-{VERSION}.dist-info"
    wheel = dist / f"{NAME}-{VERSION}-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr("autofix_os/__init__.py", "")
        archive.writestr("autofix_os/cli/main.py", "")
        archive.writestr(f"{info}/METADATA", metadata)
        archive.writestr(f"{info}/WHEEL", "Wheel-Version: 1.0\n")
        archive.writestr(f"{info}/entry_points.txt", entry_points)
        if include_license:
            archive.writestr(f"{info}/licenses/LICENSE", "MIT")
    _write_sdist(dist, include_license=include_license)
    return dist


def test_valid_artifacts_pass(tmp_path: Path) -> None:
    assert vd.verify_distribution(_make_dist(tmp_path), Path(".")) == []


def test_wheel_rejects_legacy_web_runtime_dependency(tmp_path: Path) -> None:
    metadata = DEFAULT_METADATA + "Requires-Dist: fastapi>=0.110\n"
    errors = vd.verify_distribution(_make_dist(tmp_path, metadata=metadata), Path("."))
    assert any("legacy web stack" in error for error in errors), errors


def test_wheel_rejects_missing_entry_point(tmp_path: Path) -> None:
    entry_points = "[console_scripts]\ncodemend = autofix_os.cli.main:main\n"
    errors = vd.verify_distribution(
        _make_dist(tmp_path, entry_points=entry_points), Path(".")
    )
    assert any("entry_points.txt" in error for error in errors), errors


def test_missing_license_fails_for_both_artifacts(tmp_path: Path) -> None:
    errors = vd.verify_distribution(_make_dist(tmp_path, include_license=False), Path("."))
    assert any("wheel is missing the LICENSE" in error for error in errors), errors
    assert any("sdist is missing required files" in error for error in errors), errors


def test_sdist_rejects_missing_license(tmp_path: Path) -> None:
    dist = _make_dist(tmp_path)
    next(dist.glob("*.tar.gz")).unlink()
    _write_sdist(dist, include_license=False)
    errors = vd.verify_distribution(dist, Path("."))
    assert any("sdist is missing required files" in error for error in errors), errors
