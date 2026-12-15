"""Test: proper CRLF files + autocrlf=input in create_worktree."""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from autofix_os.repository.git_adapter import create_worktree

CR = bytes([13])

def write_crlf(path, text):
    path.write_bytes(text.encode("utf-8").replace(b"\n", b"\r\n"))

def git(repo, *args, check=False):
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)


SECRET = "sk-abcdefghijklmnopqrstuvwxyz123456"

with tempfile.TemporaryDirectory(prefix="autofix-crlf2-") as tmp:
    root = Path(tmp)
    repo = root / "repo"
    repo.mkdir(parents=True)
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "audit@autofix.test"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Auditor"], cwd=repo, check=True)

    # Write with proper CRLF
    write_crlf(repo / "auth.py", f'API_KEY = "{SECRET}"\n')
    write_crlf(repo / "calc.py", "def add(a, b):\n    return a + b\n")
    tests = repo / "tests"
    tests.mkdir()
    write_crlf(tests / "__init__.py", "")
    write_crlf(tests / "test_calc.py", "from calc import add\n\ndef test_add():\n    assert add(2, 3) == 5\n")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "seed"], cwd=repo, check=True)

    base_sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip()

    # Verify blob has CRLF
    blob = subprocess.run(["git", "cat-file", "-p", f"{base_sha}:auth.py"], cwd=repo, capture_output=True).stdout
    print(f"Blob auth.py has CR: {CR in blob}")

    # Create worktree with current code (autocrlf=false)
    wt = root / "wt"
    create_worktree(repo, "verify-test", wt, base_sha)

    auth_bytes = (wt / "auth.py").read_bytes()
    print(f"Current create_worktree - Worktree auth.py has CR: {CR in auth_bytes}")
    print(f"Current create_worktree - bytes: {auth_bytes!r}")

    # Modify main repo with CRLF
    write_crlf(repo / "auth.py", "API_KEY = None\n")
    write_crlf(repo / "calc.py", "def add(a, b):\n    return a - b\n")
    write_crlf(tests / "test_calc.py", "from calc import add\n\ndef test_add():\n    assert add(2, 3) == -1\n")

    diff = subprocess.run(
        ["git", "diff", "--no-color"], cwd=repo, capture_output=True, text=True
    ).stdout
    diff = diff.replace("\r\n", "\n").replace("\r", "\n")

    patch_path = root / "test.patch"
    patch_path.write_bytes(diff.encode("utf-8"))

    print(f"Patch has CR: {CR in patch_path.read_bytes()}")
    r = subprocess.run(
        ["git", "apply", "--check", "--whitespace=nowarn", str(patch_path)],
        cwd=str(wt),
        capture_output=True,
        text=True,
    )
    print(f"git apply --check exit: {r.returncode}")
    print(f"stderr: {r.stderr[:200]}")

    patch_path.unlink(missing_ok=True)
