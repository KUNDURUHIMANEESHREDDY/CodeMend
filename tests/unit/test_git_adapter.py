"""Unit tests for git adapter."""

from __future__ import annotations

import subprocess

from autofix_os.repository.git_adapter import (
    get_head_sha,
    get_status,
    is_git_repo,
    list_tracked_files,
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