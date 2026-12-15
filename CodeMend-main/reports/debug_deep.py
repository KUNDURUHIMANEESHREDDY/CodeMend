"""Deep debug: check git config, binary file contents, apply variants."""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from autofix_os.repository.git_adapter import create_worktree, get_head_sha


def git(repo, *args, check=False):
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)


SECRET = "sk-abcdefghijklmnopqrstuvwxyz123456"

with tempfile.TemporaryDirectory(prefix="autofix-deep-") as tmp:
    root = Path(tmp)
    repo = root / "repo"
    repo.mkdir(parents=True)
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "audit@autofix.test"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Auditor"], cwd=repo, check=True)
    (repo / "auth.py").write_text(f'API_KEY = "{SECRET}"\n', encoding="utf-8", newline="\n")
    (repo / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8", newline="\n")
    tests = repo / "tests"
    tests.mkdir()
    (tests / "__init__.py").write_text("", encoding="utf-8", newline="\n")
    (tests / "test_calc.py").write_text(
        "from calc import add\n\ndef test_add():\n    assert add(2, 3) == 5\n", encoding="utf-8", newline="\n"
    )
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "seed"], cwd=repo, check=True)

    base_sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip()
    print(f"base_sha: {base_sha}")

    # Create worktree via create_worktree
    wt_python = root / "wt_python"
    create_worktree(repo, "verify-test", wt_python, base_sha)

    # Create worktree manually via git worktree add
    wt_manual = root / "wt_manual"
    r = subprocess.run(["git", "worktree", "add", "--detach", str(wt_manual), base_sha], cwd=repo, capture_output=True, text=True)
    print(f"\nManual worktree add exit: {r.returncode}, stderr: {r.stderr[:200]}")

    # Check git config of both worktrees
    for label, wt in [("python", wt_python), ("manual", wt_manual)]:
        print(f"\n=== {label} worktree config ===")
        for key in ["core.autocrlf", "core.eol", "core.filemode", "core.quotepath"]:
            r = git(wt, "config", key)
            print(f"  {key}: {r.stdout.strip()!r} (exit={r.returncode})")

    # Read worktree files in binary mode
    print(f"\n=== Binary file contents ===")
    for label, wt in [("python", wt_python), ("manual", wt_manual)]:
        print(f"\n{label} worktree:")
        auth = (wt / "auth.py").read_bytes()
        CR = b"\r"
        print(f"  auth.py bytes: {auth!r}")
        print(f"  auth.py has CR: {CR in auth}")
        calc = (wt / "calc.py").read_bytes()
        print(f"  calc.py has CR: {CR in calc}")

    # Modify main repo
    (repo / "auth.py").write_text("API_KEY = None\n", encoding="utf-8", newline="\n")
    (repo / "calc.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8", newline="\n")
    (tests / "test_calc.py").write_text(
        "from calc import add\n\ndef test_add():\n    assert add(2, 3) == -1\n", encoding="utf-8", newline="\n"
    )

    diff = subprocess.run(
        ["git", "diff", "--no-color"], cwd=repo, capture_output=True, text=True
    ).stdout
    diff = diff.replace("\r\n", "\n").replace("\r", "\n")

    patch_path = root / "test.patch"
    patch_path.write_bytes(diff.encode("utf-8"))

    # Try git apply --check on both worktrees
    for label, wt in [("python", wt_python), ("manual", wt_manual)]:
        print(f"\n=== git apply --check on {label} worktree ===")
        r = subprocess.run(
            ["git", "apply", "--check", "--whitespace=nowarn", str(patch_path)],
            cwd=str(wt),
            capture_output=True,
            text=True,
        )
        print(f"  exit: {r.returncode}")
        print(f"  stderr: {r.stderr[:200]}")

        # Try with --cached
        r2 = subprocess.run(
            ["git", "apply", "--cached", "--check", "--whitespace=nowarn", str(patch_path)],
            cwd=str(wt),
            capture_output=True,
            text=True,
        )
        print(f"  --cached exit: {r2.returncode}")
        print(f"  --cached stderr: {r2.stderr[:200]}")

        # Check git status
        r3 = git(wt, "status", "--short")
        print(f"  status: {r3.stdout[:200]}")

        # Reset worktree to HEAD
        git(wt, "checkout", "-f", "--", ".")

    # Also try applying to main repo directly
    print(f"\n=== git apply --check on main repo (already modified) ===")
    r = subprocess.run(
        ["git", "apply", "--check", "--whitespace=nowarn", str(patch_path)],
        cwd=str(repo),
        capture_output=True,
        text=True,
    )
    print(f"  exit: {r.returncode}")
    print(f"  stderr: {r.stderr[:200]}")

    # Check if git apply works from repo root on worktree path
    print(f"\n=== git apply --check with worktree path as arg ===")
    r = subprocess.run(
        ["git", "apply", "--check", "--whitespace=nowarn", str(patch_path)],
        cwd=str(repo),
        capture_output=True,
        text=True,
    )
    # This applies to repo (already modified) - should fail

    patch_path.unlink(missing_ok=True)
