"""Test git apply on worktree - check bytes and try without --check."""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from autofix_os.repository.git_adapter import create_worktree, get_head_sha


def git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)


SECRET = "sk-abcdefghijklmnopqrstuvwxyz123456"

with tempfile.TemporaryDirectory(prefix="autofix-min2-") as tmp:
    root = Path(tmp)
    repo = root / "repo"
    repo.mkdir(parents=True)
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "audit@autofix.test")
    git(repo, "config", "user.name", "Auditor")
    (repo / "auth.py").write_text(f'API_KEY = "{SECRET}"\n', encoding="utf-8")
    (repo / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    tests = repo / "tests"
    tests.mkdir()
    (tests / "__init__.py").write_text("", encoding="utf-8")
    (tests / "test_calc.py").write_text(
        "from calc import add\n\ndef test_add():\n    assert add(2, 3) == 5\n", encoding="utf-8"
    )
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "seed")

    base_sha = get_head_sha(repo)
    wt = root / "wt"
    create_worktree(repo, "verify-test", wt, base_sha)

    # Modify main repo
    (repo / "auth.py").write_text("API_KEY = None\n", encoding="utf-8")
    (repo / "calc.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    (tests / "test_calc.py").write_text(
        "from calc import add\n\ndef test_add():\n    assert add(2, 3) == -1\n", encoding="utf-8"
    )

    diff = subprocess.run(
        ["git", "diff", "--no-color"], cwd=repo, capture_output=True, text=True
    ).stdout
    diff = diff.replace("\r\n", "\n").replace("\r", "\n")

    # Write patch file and check exact bytes
    patch_path = root / "test.patch"
    patch_path.write_bytes(diff.encode("utf-8"))
    raw = patch_path.read_bytes()
    CR = b"\r"
    print(f"patch bytes has CR: {CR in raw}")
    print(f"patch first 200 bytes: {raw[:200]}")

    # Try git apply --check
    print("\n=== git apply --check ===")
    r1 = subprocess.run(
        ["git", "apply", "--check", "--whitespace=nowarn", str(patch_path)],
        cwd=str(wt),
        capture_output=True,
        text=True,
    )
    print(f"exit: {r1.returncode}")
    print(f"stderr: {r1.stderr[:300]}")

    # Try git apply (without --check)
    print("\n=== git apply (no --check) ===")
    r2 = subprocess.run(
        ["git", "apply", "--whitespace=nowarn", str(patch_path)],
        cwd=str(wt),
        capture_output=True,
        text=True,
    )
    print(f"exit: {r2.returncode}")
    print(f"stderr: {r2.stderr[:300]}")

    # Check worktree after apply attempt
    print("\n=== Worktree auth.py after apply attempt ===")
    print(repr((wt / "auth.py").read_text(encoding="utf-8")))

    # Try git apply --check with 3-way
    print("\n=== git apply --check --3way ===")
    r3 = subprocess.run(
        ["git", "apply", "--check", "--3way", "--whitespace=nowarn", str(patch_path)],
        cwd=str(wt),
        capture_output=True,
        text=True,
    )
    print(f"exit: {r3.returncode}")
    print(f"stderr: {r3.stderr[:300]}")
