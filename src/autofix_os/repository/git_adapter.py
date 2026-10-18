"""Local Git repository adapter (read-only operations for Phase 1)."""

from __future__ import annotations

import contextlib
import subprocess
from dataclasses import dataclass
from pathlib import Path


class GitError(Exception):
    """Raised when a git command fails."""


def _run(args: list[str], cwd: Path, timeout: int = 30) -> str:
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as exc:
        raise GitError("git executable not found") from exc
    except subprocess.TimeoutExpired as exc:
        raise GitError(f"git command timed out: {' '.join(args)}") from exc
    if proc.returncode != 0:
        raise GitError(proc.stderr.strip() or f"git failed: {' '.join(args)}")
    return proc.stdout


@dataclass
class RepoStatus:
    is_git_repo: bool
    head_sha: str | None
    branch: str | None
    is_dirty: bool
    changed_files: list[str]


def is_git_repo(path: Path) -> bool:
    if not path.exists() or not path.is_dir():
        return False
    try:
        out = _run(["rev-parse", "--is-inside-work-tree"], cwd=path, timeout=10)
    except GitError:
        return False
    return out.strip() == "true"


def get_head_sha(path: Path) -> str | None:
    if not is_git_repo(path):
        return None
    try:
        return _run(["rev-parse", "HEAD"], cwd=path, timeout=10).strip()
    except GitError:
        return None


def get_branch(path: Path) -> str | None:
    if not is_git_repo(path):
        return None
    try:
        out = _run(["rev-parse", "--abbrev-ref", "HEAD"], cwd=path, timeout=10).strip()
    except GitError:
        return None
    if out == "HEAD":
        return None  # detached
    return out


def get_status(path: Path) -> RepoStatus:
    if not is_git_repo(path):
        return RepoStatus(is_git_repo=False, head_sha=None, branch=None, is_dirty=False, changed_files=[])
    head = get_head_sha(path)
    branch = get_branch(path)
    try:
        out = _run(["status", "--porcelain"], cwd=path, timeout=10)
    except GitError:
        return RepoStatus(is_git_repo=False, head_sha=None, branch=None, is_dirty=False, changed_files=[])
    changed: list[str] = []
    for line in out.splitlines():
        if not line.strip():
            continue
        # porcelain format: XY path (or XY orig -> new)
        parts = line.strip().split(maxsplit=1)
        if len(parts) == 2:
            changed.append(parts[1].split(" -> ")[-1])
    return RepoStatus(
        is_git_repo=True,
        head_sha=head,
        branch=branch,
        is_dirty=bool(changed),
        changed_files=changed,
    )


def list_tracked_files(path: Path, timeout: int = 30) -> list[str]:
    if not is_git_repo(path):
        return []
    try:
        out = _run(["ls-files"], cwd=path, timeout=timeout)
    except GitError:
        return []
    return [line for line in out.splitlines() if line.strip()]
def create_worktree(repo_path: Path, branch: str, target_dir: Path, base_sha: str | None = None) -> Path:
    """Create a Git worktree for isolated repair. Returns target_dir."""
    base = base_sha or get_head_sha(repo_path)
    if base is None:
        raise GitError("cannot determine base commit")
    target_dir.parent.mkdir(parents=True, exist_ok=True)
    _run(["worktree", "add", "-b", branch, str(target_dir), base], cwd=repo_path, timeout=60)
    return target_dir


def remove_worktree(repo_path: Path, target_dir: Path) -> None:
    with contextlib.suppress(GitError):
        _run(["worktree", "remove", "--force", str(target_dir)], cwd=repo_path, timeout=60)
    # prune
    with contextlib.suppress(GitError):
        _run(["worktree", "prune"], cwd=repo_path, timeout=30)
