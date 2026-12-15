"""Patch application and diff utilities (isolated worktree only)."""

from __future__ import annotations

import subprocess
from pathlib import Path

from autofix_os.repository.git_adapter import normalize_patch_diff


def apply_unified_diff(worktree: Path, diff_text: str) -> bool:
    """Apply a unified diff in the worktree. Returns True on success."""
    try:
        # Pass bytes: text-mode stdin translates "\n" to "\r\n" on Windows,
        # which makes git apply see CR in every context line and reject the
        # patch. The diff is UTF-8 by construction (surrogateescape preserves
        # non-UTF-8 source bytes captured by generate_diff).
        # Use --ignore-space-change so context matching ignores line-ending
        # differences between the diff (LF) and worktree files (CRLF on Windows).
        proc = subprocess.run(
            ["git", "apply", "--whitespace=nowarn", "--ignore-space-change", "-"],
            cwd=str(worktree),
            input=normalize_patch_diff(diff_text).encode("utf-8", "surrogateescape"),
            capture_output=True,
            timeout=60,
        )
    except Exception:
        return False
    return proc.returncode == 0


def generate_diff(worktree: Path, base_sha: str) -> str:
    try:
        proc = subprocess.run(
            ["git", "diff", base_sha],
            cwd=str(worktree),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="surrogateescape",
            timeout=60,
        )
    except Exception:
        return ""
    return proc.stdout


def changed_files(worktree: Path) -> list[str]:
    try:
        proc = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=str(worktree),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
    except Exception:
        return []
    out: list[str] = []
    for line in proc.stdout.splitlines():
        if line.strip():
            out.append(line.strip().split()[-1])
    return out


def revert_worktree(worktree: Path) -> None:
    # The decoding is explicit: a strict locale decode would kill the reader
    # thread and silently truncate the captured output.
    subprocess.run(
        ["git", "checkout", "--", "."],
        cwd=str(worktree),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    subprocess.run(
        ["git", "clean", "-fd"],
        cwd=str(worktree),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )