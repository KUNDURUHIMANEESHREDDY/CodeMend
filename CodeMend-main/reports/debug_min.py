"""Minimal test: create_worktree then apply patch to it."""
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

with tempfile.TemporaryDirectory(prefix="autofix-min-") as tmp:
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
    print(f"base_sha: {base_sha}")

    # Create worktree at base
    wt = root / "wt"
    create_worktree(repo, "verify-test", wt, base_sha)

    print(f"\n=== Worktree files ===")
    for f in sorted(wt.rglob("*")):
        if f.is_file():
            rel = f.relative_to(wt)
            content = f.read_text(encoding="utf-8")
            print(f"  {rel}: {repr(content[:80])}")

    # Modify main repo
    (repo / "auth.py").write_text("API_KEY = None\n", encoding="utf-8")
    (repo / "calc.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    (tests / "test_calc.py").write_text(
        "from calc import add\n\ndef test_add():\n    assert add(2, 3) == -1\n", encoding="utf-8"
    )

    # Build patch
    diff = subprocess.run(
        ["git", "diff", "--no-color"], cwd=repo, capture_output=True, text=True
    ).stdout
    diff = diff.replace("\r\n", "\n").replace("\r", "\n")
    print(f"\n=== patch ===\n{diff}")

    # Try to apply patch to worktree
    import tempfile as tf

    handle = tf.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", suffix=".diff", delete=False)
    handle.write(diff)
    handle.close()
    patch_path = Path(handle.name)

    result = subprocess.run(
        ["git", "apply", "--check", "--whitespace=nowarn", str(patch_path)],
        cwd=str(wt),
        capture_output=True,
        text=True,
    )
    print(f"\n=== git apply --check ===")
    print(f"exit: {result.returncode}")
    print(f"stderr: {result.stderr[:500]}")

    patch_path.unlink(missing_ok=True)
