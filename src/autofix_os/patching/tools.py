"""Narrow patch tools for LLM interaction inside isolated worktrees."""

from __future__ import annotations

import re
import stat
from pathlib import Path
from typing import Any

from autofix_os.patching.diff_policy import DiffPolicy
from autofix_os.patching.patcher import apply_unified_diff, generate_diff
from autofix_os.security.path_safety import safe_relative_path


def read_file(worktree: Path, path: str, offset: int = 1, limit: int = 200) -> str:
    """Read a bounded window of lines from a file safely inside worktree."""
    full_path = safe_relative_path(worktree, path)
    if not full_path.exists() or not full_path.is_file():
        raise FileNotFoundError(f"File not found: {path}")

    content = full_path.read_text(encoding="utf-8", errors="replace")
    lines = content.splitlines()

    start_idx = max(0, offset - 1)
    end_idx = min(len(lines), start_idx + limit)
    selected = lines[start_idx:end_idx]
    return "\n".join(selected) + ("\n" if selected else "")


def search_code(worktree: Path, query: str, path: str | None = None) -> list[dict[str, Any]]:
    """Search for string or regex pattern in worktree files."""
    search_root = worktree
    if path:
        search_root = safe_relative_path(worktree, path)

    pattern = re.compile(query, re.IGNORECASE)
    matches: list[dict[str, Any]] = []
    ignored_dirs = {".git", ".venv", "venv", "node_modules", "__pycache__"}

    for p in search_root.rglob("*"):
        if any(ign in p.parts for ign in ignored_dirs):
            continue
        try:
            # A repository can commit a symlink (or a FIFO) that points out of
            # the worktree or blocks forever; only regular, contained files
            # are read.
            if not stat.S_ISREG(p.lstat().st_mode):
                continue
            p.resolve(strict=True).relative_to(worktree.resolve())
        except (OSError, ValueError):
            continue

        try:
            rel_path = str(p.relative_to(worktree)).replace("\\", "/")
            lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
            for line_no, line in enumerate(lines, start=1):
                if pattern.search(line):
                    matches.append(
                        {
                            "file": rel_path,
                            "line_no": line_no,
                            "line": line.strip(),
                        }
                    )
                    if len(matches) >= 100:  # Bound max matches
                        return matches
        except Exception:
            continue

    return matches


def propose_patch(
    worktree: Path,
    diff_text: str,
    policy: DiffPolicy | None = None,
    *,
    protected_patterns: list[str] | None = None,
) -> tuple[bool, str]:
    """Validate diff policy and apply patch in worktree.

    The always-protected core (the test tree, the runner configuration, the
    policy files) is enforced by
    :class:`~autofix_os.patching.diff_policy.DiffPolicy` itself, so a patch
    that would grade itself is refused even when the caller passes no policy
    at all. ``protected_patterns`` adds the operator's own entries on top of
    the ones the policy already carries.
    """
    if policy is None:
        policy = DiffPolicy()
    if protected_patterns:
        merged = list(policy.protected_patterns)
        for entry in protected_patterns:
            if entry not in merged:
                merged.append(entry)
        policy.protected_patterns = merged

    policy.validate_patch(diff_text, worktree=worktree)
    applied = apply_unified_diff(worktree, diff_text)
    if not applied:
        return False, "git apply rejected the unified diff"
    return True, "Patch applied successfully"


def inspect_diff(worktree: Path, base_sha: str) -> str:
    """Inspect current uncommitted changes relative to base commit."""
    return generate_diff(worktree, base_sha)
