"""Repository package."""

from autofix_os.repository.git_adapter import (
    GitError,
    RepoStatus,
    apply_patch_to_new_branch,
    create_worktree,
    get_branch,
    get_head_sha,
    get_status,
    is_git_repo,
    list_tracked_files,
    remove_worktree,
)

__all__ = [
    "GitError",
    "RepoStatus",
    "apply_patch_to_new_branch",
    "create_worktree",
    "get_branch",
    "get_head_sha",
    "get_status",
    "is_git_repo",
    "list_tracked_files",
    "remove_worktree",
]