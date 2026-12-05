"""The agent-facing search tool must stay inside the worktree.

``search_code`` walks a repository the agent is repairing. A committed symlink
can point outside it (for example at an SSH key), so a candidate file is only
read when it is a regular non-symlink whose resolved path stays inside the
worktree.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from autofix_os.patching.tools import search_code


def test_a_symlink_out_of_the_worktree_is_not_read(tmp_path: Path) -> None:
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (worktree / "app.py").write_text("needle = 1\n", encoding="utf-8")
    outside = tmp_path / "outside.txt"
    outside.write_text("needle outside\n", encoding="utf-8")
    try:
        (worktree / "link.txt").symlink_to(outside)
    except OSError:
        pytest.skip("creating symlinks requires a privilege this host does not grant")

    matches = search_code(worktree, "needle")

    assert [m["file"] for m in matches] == ["app.py"]


@pytest.mark.skipif(os.name == "nt", reason="named pipes are POSIX-only")
def test_a_fifo_is_not_opened(tmp_path: Path) -> None:
    worktree = tmp_path / "wt"
    worktree.mkdir()
    os.mkfifo(worktree / "pipe")
    (worktree / "app.py").write_text("needle = 1\n", encoding="utf-8")

    matches = search_code(worktree, "needle")

    assert [m["file"] for m in matches] == ["app.py"]


def test_a_directory_link_out_of_the_worktree_is_not_read(tmp_path: Path) -> None:
    """A junction on Windows (no privilege) or a dir symlink on POSIX."""
    import subprocess

    worktree = tmp_path / "wt"
    worktree.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("needle outside\n", encoding="utf-8")
    (worktree / "app.py").write_text("needle = 1\n", encoding="utf-8")
    link = worktree / "link"
    if os.name == "nt":
        created = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(outside)],
            capture_output=True,
            check=False,
        ).returncode == 0
    else:
        try:
            link.symlink_to(outside, target_is_directory=True)
            created = True
        except OSError:
            created = False
    if not created:
        pytest.skip("could not create a directory link on this host")

    matches = search_code(worktree, "needle")

    assert [m["file"] for m in matches] == ["app.py"]
