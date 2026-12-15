"""Test: normalize worktree files to LF after checkout."""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from autofix_os.repository.git_adapter import create_worktree

CR = bytes([13])


def git(repo, *args, check=False):
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)


SECRET = "sk-abcdefghijklmnopqrstuvwxyz123456"

with tempfile.TemporaryDirectory(prefix="autofix-norm-") as tmp:
    root = Path(tmp)
    repo = root / "repo"
    repo.mkdir(parents=True)
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "audit@autofix.test"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Auditor"], cwd=repo, check=True)

    # Write with CRLF
    (repo / "auth.py").write_text(f'API_KEY = "{SECRET}"\r\n', encoding="utf-8")
    (repo / "calc.py").write_text("def add(a, b):\r\n    return a + b\r\n", encoding="utf-8")
    tests = repo / "tests"
    tests.mkdir()
    (tests / "__init__.py").write_text("", encoding="utf-8")
    (tests / "test_calc.py").write_text(
        "from calc import add\r\n\r\ndef test_add():\r\n    assert add(2, 3) == 5\r\n", encoding="utf-8"
    )
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "seed"], cwd=repo, check=True)

    base_sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip()

    # Create worktree (uses LF overrides but autocrlf=false, so CRLF stays)
    wt = root / "wt"
    create_worktree(repo, "verify-test", wt, base_sha)

    # Check worktree files before normalization
    auth_bytes = (wt / "auth.py").read_bytes()
    print(f"Before normalization - Worktree auth.py has CR: {CR in auth_bytes}")
    print(f"Before normalization - bytes: {auth_bytes!r}")

    # Normalize all worktree files to LF
    for f in wt.rglob("*"):
        if f.is_file() and f.name != ".git":
            data = f.read_bytes()
            if CR in data:
                f.write_bytes(data.replace(b"\r\n", b"\n").replace(b"\r", b"\n"))

    # Check after normalization
    auth_bytes = (wt / "auth.py").read_bytes()
    print(f"After normalization - Worktree auth.py has CR: {CR in auth_bytes}")
    print(f"After normalization - bytes: {auth_bytes!r}")

    # Modify main repo with CRLF
    (repo / "auth.py").write_text("API_KEY = None\r\n", encoding="utf-8")
    (repo / "calc.py").write_text("def add(a, b):\r\n    return a - b\r\n", encoding="utf-8")
    (tests / "test_calc.py").write_text(
        "from calc import add\r\n\r\ndef test_add():\r\n    assert add(2, 3) == -1\r\n", encoding="utf-8"
    )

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
