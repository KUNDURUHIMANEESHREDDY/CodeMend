"""Path safety helpers: canonicalization, traversal and symlink checks."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path


class PathSafetyError(Exception):
    pass


def canonicalize(path: str | Path) -> Path:
    p = Path(path).expanduser()
    try:
        resolved = p.resolve(strict=False)
    except Exception as exc:
        raise PathSafetyError(f"cannot resolve path: {path}") from exc
    return resolved


def is_within(path: Path, roots: Iterable[Path]) -> bool:
    for root in roots:
        try:
            path.relative_to(root.resolve())
            return True
        except ValueError:
            continue
    return False


def validate_repo_path(path: str | Path, allowed_roots: list[Path]) -> Path:
    resolved = canonicalize(path)
    if not resolved.exists() or not resolved.is_dir():
        raise PathSafetyError("path does not exist or is not a directory")
    # reject obviously dangerous roots
    dangerous = {Path("/"), Path("C:\\\\"), Path("C:/")}
    if resolved in dangerous:
        raise PathSafetyError("refusing system root as repository")
    if allowed_roots and not is_within(resolved, allowed_roots):
        raise PathSafetyError("path is outside allowed repository roots")
    # symlink escape check: ensure resolved stays under a root after resolving
    return resolved


def safe_relative_path(base: Path, candidate: str) -> Path:
    """Resolve a relative candidate against base and ensure it stays inside base."""
    # reject absolute and traversal
    p = Path(candidate)
    if p.is_absolute():
        raise PathSafetyError("absolute paths are not allowed")
    if any(part in ("..",) for part in p.parts):
        raise PathSafetyError("path traversal is not allowed")
    full = (base / p).resolve()
    try:
        full.relative_to(base.resolve())
    except ValueError as exc:
        raise PathSafetyError("path escapes repository root") from exc
    return full