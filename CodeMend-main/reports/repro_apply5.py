"""Throwaway repro: apply_patch_to_new_branch on Windows (LF patch, real flow).

Run: python reports/repro_apply5.py
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from autofix_os.repository.git_adapter import apply_patch_to_new_branch, get_head_sha  # noqa: E402


def git(repo: Path, *a: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(["git", *a], cwd=repo, capture_output=True, check=True)


with tempfile.TemporaryDirectory(prefix="autofix-apply5-") as tmp:
    repo = Path(tmp) / "repo"
    repo.mkdir(parents=True)
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "a@b.c")
    git(repo, "config", "user.name", "A")
    (repo / "hello.py").write_bytes(b"def hello():\n    return 1\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "seed")
    base = get_head_sha(repo) or ""

    # An LF patch, exactly as generate_diff (text=True capture) would persist it.
    (repo / "hello.py").write_bytes(b"def hello():\n    return 2\n")
    raw = subprocess.run(
        ["git", "-c", "core.autocrlf=false", "diff", "--no-color"], cwd=repo, capture_output=True
    ).stdout
    diff = raw.decode("utf-8")
    subprocess.run(["git", "checkout", "--", "hello.py"], cwd=repo, capture_output=True, check=True)
    print("patch repr:", repr(diff))

    try:
        sha = apply_patch_to_new_branch(repo, diff, "autofix/ctx", base)
        print("APPLIED ->", sha)
        blob = subprocess.run(
            ["git", "show", f"{sha}:hello.py"], cwd=repo, capture_output=True
        ).stdout
        print("committed blob bytes:", repr(blob))
        print("blob has CRLF:", b"\r\n" in blob)
    except Exception as exc:  # noqa: BLE001
        print(f"FAILED: {type(exc).__name__}: {exc}")
