"""Patching package."""

from autofix_os.patching.patcher import (
    apply_unified_diff,
    changed_files,
    generate_diff,
    revert_worktree,
)

__all__ = ["apply_unified_diff", "changed_files", "generate_diff", "revert_worktree"]