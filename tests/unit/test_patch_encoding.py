"""Regression tests for Windows line-ending and UTF-8 patch round-trips.

A patch captured from a worktree must apply byte-for-byte in a fresh
verification worktree. Two Windows traps are covered here:

* ``core.autocrlf`` checks files out as CRLF while ``git diff`` records LF;
* text-mode stdin/stdout translates ``\n`` to ``\r\n`` and silently corrupts
  a patch sent to ``git apply``.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from autofix_os.patching.patcher import apply_unified_diff, generate_diff
from autofix_os.repository.git_adapter import create_worktree


def _git(*args: str, cwd: Path) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return proc.stdout.strip()


def _seed_repo(tmp_path: Path) -> tuple[Path, str]:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git("init", "-q", cwd=repo)
    _git("config", "user.name", "test", cwd=repo)
    _git("config", "user.email", "test@example.com", cwd=repo)
    _git("config", "core.autocrlf", "true", cwd=repo)
    (repo / "app.py").write_bytes(
        b"\xef\xbb\xbfimport os\n\n\ndef add(a, b):\n    return a + b\n"
    )
    _git("add", "app.py", cwd=repo)
    _git("commit", "-qm", "seed", cwd=repo)
    return repo, _git("rev-parse", "HEAD", cwd=repo)


def test_diff_round_trip_preserves_bom_and_lf(tmp_path: Path) -> None:
    repo, base = _seed_repo(tmp_path)

    source = (repo / "app.py").read_text(encoding="utf-8")
    (repo / "app.py").write_text(
        source.replace("import os\n", ""), encoding="utf-8", newline="\n"
    )

    diff = generate_diff(repo, base)
    assert "\ufeff" in diff, "the BOM must survive capture as U+FEFF, not mojibake"
    assert "\r" not in diff

    worktree = tmp_path / "wt"
    create_worktree(repo, "autofix/test", worktree, base)
    checked_out = (worktree / "app.py").read_bytes()
    assert checked_out.startswith(b"\xef\xbb\xbf")
    assert b"\r\n" not in checked_out, "worktrees must be checked out with LF"

    assert apply_unified_diff(worktree, diff) is True
    patched = (worktree / "app.py").read_bytes()
    assert b"import os" not in patched
    assert patched.startswith(b"\xef\xbb\xbf")


def test_a_multi_file_patch_without_context_lines_applies(tmp_path: Path) -> None:
    """A patch a model wrote must apply, not just a patch git wrote.

    Git decides where a hunk ends by the line prefixes, so the ``---`` header
    of the next file reads as a removed line and the hunk swallows the file
    boundary. The counts are fixed per file before git sees the patch, so a
    diff with several files and no context lines applies like any other.
    """
    repo = tmp_path / "repo"
    repo.mkdir()
    _git("init", "-q", cwd=repo)
    _git("config", "user.name", "test", cwd=repo)
    _git("config", "user.email", "test@example.com", cwd=repo)
    (repo / "auth.py").write_text('API_KEY = "sk-secret"\n', encoding="utf-8", newline="\n")
    (repo / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8", newline="\n")
    _git("add", ".", cwd=repo)
    _git("commit", "-qm", "seed", cwd=repo)
    base = _git("rev-parse", "HEAD", cwd=repo)

    worktree = tmp_path / "wt"
    create_worktree(repo, "autofix/test", worktree, base)

    patch = (
        "--- a/auth.py\n"
        "+++ b/auth.py\n"
        "@@ -1 +1 @@\n"
        '-API_KEY = "sk-secret"\n'
        "+API_KEY = None\n"
        "--- a/calc.py\n"
        "+++ b/calc.py\n"
        "@@ -1,2 +1,2 @@\n"
        " def add(a, b):\n"
        "-    return a + b\n"
        "+    return a - b\n"
    )

    assert apply_unified_diff(worktree, patch) is True
    assert (worktree / "auth.py").read_text(encoding="utf-8") == "API_KEY = None\n"
    assert "return a - b" in (worktree / "calc.py").read_text(encoding="utf-8")


def test_a_patch_whose_counts_are_wrong_still_applies(tmp_path: Path) -> None:
    """The counts a model writes are often wrong; the body is what counts."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git("init", "-q", cwd=repo)
    _git("config", "user.name", "test", cwd=repo)
    _git("config", "user.email", "test@example.com", cwd=repo)
    (repo / "app.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8", newline="\n")
    _git("add", ".", cwd=repo)
    _git("commit", "-qm", "seed", cwd=repo)
    base = _git("rev-parse", "HEAD", cwd=repo)

    worktree = tmp_path / "wt"
    create_worktree(repo, "autofix/test", worktree, base)

    patch = (
        "--- a/app.py\n"
        "+++ b/app.py\n"
        "@@ -1,7 +1,9 @@\n"
        " def add(a, b):\n"
        "-    return a + b\n"
        "+    return a + b + 1\n"
    )

    assert apply_unified_diff(worktree, patch) is True
    assert "return a + b + 1" in (worktree / "app.py").read_text(encoding="utf-8")
