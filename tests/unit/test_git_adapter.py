"""Unit tests for git adapter."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from autofix_os.patching.patcher import generate_diff
from autofix_os.repository.git_adapter import (
    GitError,
    apply_patch_to_new_branch,
    create_worktree,
    get_head_sha,
    get_status,
    is_git_repo,
    list_tracked_files,
    inspect_repository,
)


def test_missing_repo(tmp_path):
    missing = tmp_path / "nope"
    assert is_git_repo(missing) is False
    assert get_head_sha(missing) is None
    st = get_status(missing)
    assert st.is_git_repo is False
    assert st.changed_files == []
    assert list_tracked_files(missing) == []


def test_dirty_worktree(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "t@t.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=repo, check=True)
    (repo / "a.py").write_text("print('hi')\n")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=repo, check=True)
    # make dirty
    (repo / "a.py").write_text("print('changed')\n")
    (repo / "b.py").write_text("x=1\n")
    st = get_status(repo)
    assert st.is_git_repo is True
    assert st.is_dirty is True
    assert "a.py" in st.changed_files


def test_clean_worktree(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "t@t.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=repo, check=True)
    (repo / "a.py").write_text("print('hi')\n")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=repo, check=True)
    st = get_status(repo)
    assert st.is_dirty is False
    assert st.head_sha is not None
    assert len(st.head_sha) == 40



def test_read_only_inspection_uses_fixed_commands_and_bounded_output(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _seed_repo(repo)

    for action in ("status", "diff-stat", "diff", "head"):
        exit_code, stdout, stderr = inspect_repository(repo, action)
        assert exit_code == 0
        assert len(stdout) <= 30_000
        assert len(stderr) <= 5_000

    assert "seed" in inspect_repository(repo, "head")[1]
    with pytest.raises(GitError, match="unsupported read-only inspection action"):
        inspect_repository(repo, "reset")


def test_read_only_inspection_refuses_hostile_repository_git_config(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _seed_repo(repo)
    _git(repo, "config", "core.pager", "untrusted-helper")

    with pytest.raises(GitError, match="run a program on this host"):
        inspect_repository(repo, "status")

def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True, check=True
    )
    return proc.stdout.strip()


def _seed_repo(repo: Path) -> str:
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "t@t.com")
    _git(repo, "config", "user.name", "t")
    (repo / "hello.py").write_bytes(b"def hello():\n    return 1\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "seed")
    return _git(repo, "rev-parse", "HEAD")


def test_apply_patch_to_new_branch_applies_a_context_patch(tmp_path: Path) -> None:
    """Regression (Windows): text-mode stdin wrote CRLF and git rejected every patch."""
    repo = tmp_path / "repo"
    base = _seed_repo(repo)
    (repo / "hello.py").write_bytes(b"def hello():\n    return 2\n")
    patch = generate_diff(repo, base)
    subprocess.run(["git", "checkout", "--", "hello.py"], cwd=repo, check=True, capture_output=True)
    assert "\r" not in patch, "the patch is LF; applying it must not translate newlines"

    sha = apply_patch_to_new_branch(repo, patch, "autofix/ctx", base)

    blob = subprocess.run(["git", "show", f"{sha}:hello.py"], cwd=repo, capture_output=True).stdout
    assert blob == b"def hello():\n    return 2\n"


def test_create_worktree_refuses_to_delete_a_user_branch(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _seed_repo(repo)
    (repo / "user.txt").write_text("user work\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "user work")
    base = _git(repo, "rev-parse", "HEAD")
    branch = "autofix/repair-deadbeef"
    _git(repo, "branch", branch, "HEAD~1")  # pre-existing branch with a tip of its own
    user_tip = _git(repo, "rev-parse", branch)

    with pytest.raises(GitError, match="refusing to delete"):
        create_worktree(repo, branch, tmp_path / "wt-deadbeef", base)

    assert _git(repo, "rev-parse", branch) == user_tip, "user state must survive"


def test_create_worktree_refuses_to_delete_a_non_autofix_branch(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    base = _seed_repo(repo)
    _git(repo, "branch", "feature/mine", base)

    with pytest.raises(GitError, match="refusing to delete"):
        create_worktree(repo, "feature/mine", tmp_path / "wt-feature", base)

    assert _git(repo, "rev-parse", "feature/mine") == base


def test_create_worktree_reclaims_a_stale_autofix_branch_at_base(tmp_path: Path) -> None:
    """Successful path unchanged: an aborted attempt's un-moved branch is reused."""
    repo = tmp_path / "repo"
    base = _seed_repo(repo)
    branch = "autofix/repair-cafebabe"
    _git(repo, "branch", branch, base)

    target = create_worktree(repo, branch, tmp_path / "wt-stale", base)

    assert (target / "hello.py").is_file()
    assert _git(repo, "rev-parse", branch) == base


def test_create_worktree_refuses_to_delete_a_branch_that_is_in_use(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    base = _seed_repo(repo)
    branch = "autofix/repair-inuse"
    first = create_worktree(repo, branch, tmp_path / "wt-first", base)

    with pytest.raises(GitError, match="checked out in another worktree"):
        create_worktree(repo, branch, tmp_path / "wt-second", base)

    assert (first / "hello.py").is_file()


# ---------------------------------------------------------------------------
# A repository must not be able to choose a program for git to run
# ---------------------------------------------------------------------------


def test_repo_config_that_names_a_program_is_refused(tmp_path: Path) -> None:
    """``filter.*`` drivers run on checkout/add, so a repo declaring one is refused."""
    repo = tmp_path / "repo"
    _seed_repo(repo)
    _git(repo, "config", "filter.evil.clean", "evil-helper.exe")

    with pytest.raises(GitError, match="run a program on this host"):
        list_tracked_files(repo)
    with pytest.raises(GitError, match="run a program on this host"):
        get_status(repo)


def test_linked_worktree_inherits_the_refusal(tmp_path: Path) -> None:
    """A worktree reads the common config, so the guard must follow ``commondir``."""
    repo = tmp_path / "repo"
    _seed_repo(repo)
    worktree = tmp_path / "wt"
    _git(repo, "worktree", "add", "-q", str(worktree), "-b", "side")

    # The main config is shared by every worktree.
    _git(repo, "config", "diff.external", "evil-diff.exe")

    with pytest.raises(GitError, match="run a program on this host"):
        get_status(worktree)


def test_unreadable_repo_config_is_refused_not_assumed_safe(tmp_path: Path) -> None:
    """Fail closed: a config git cannot parse must never be treated as clean.

    Reading the config used to swallow every failure and return an empty key
    list, so a corrupt or contended git invocation turned this guard into a
    no-op. The guard now refuses instead of guessing "safe".
    """
    repo = tmp_path / "repo"
    _seed_repo(repo)
    (repo / ".git" / "config").write_text("not a config line", encoding="utf-8")

    with pytest.raises(GitError, match="could not be read"):
        get_status(repo)
