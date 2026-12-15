"""Unit tests for narrow patch tools and diff policies."""

from __future__ import annotations

import pytest

from autofix_os.patching.diff_policy import DiffPolicy, DiffPolicyViolationError
from autofix_os.patching.tools import (
    inspect_diff,
    propose_patch,
    read_file,
    search_code,
)
from autofix_os.security.path_safety import PathSafetyError


@pytest.fixture
def sample_worktree(tmp_path):
    wt = tmp_path / "worktree"
    wt.mkdir()
    import subprocess

    subprocess.run(["git", "init", "-q"], cwd=wt, check=True)
    subprocess.run(["git", "config", "user.email", "test@test.com"], cwd=wt, check=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=wt, check=True)
    # Ensure LF line endings on Windows so git apply works with LF patches
    subprocess.run(["git", "config", "core.autocrlf", "false"], cwd=wt, check=True)

    src = wt / "src"
    src.mkdir()
    (src / "main.py").write_text("line 1\nline 2\nline 3\nline 4\nline 5\n", newline="\n")
    (src / "auth.py").write_text("SECRET_KEY = 'exposed'\n", newline="\n")

    subprocess.run(["git", "add", "."], cwd=wt, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=wt, check=True)
    return wt


def test_read_file_within_worktree(sample_worktree):
    content = read_file(sample_worktree, "src/main.py", offset=2, limit=2)
    assert content.strip() == "line 2\nline 3"


def test_read_file_rejects_path_traversal(sample_worktree):
    with pytest.raises(PathSafetyError):
        read_file(sample_worktree, "../outside.txt")


def test_search_code_finds_matches(sample_worktree):
    matches = search_code(sample_worktree, "SECRET_KEY")
    assert len(matches) == 1
    assert matches[0]["file"] == "src/auth.py"
    assert "SECRET_KEY = 'exposed'" in matches[0]["line"]


def test_propose_patch_valid(sample_worktree):
    patch = """--- a/src/auth.py
+++ b/src/auth.py
@@ -1 +1 @@
-SECRET_KEY = 'exposed'
+SECRET_KEY = None
"""
    success, msg = propose_patch(sample_worktree, patch)
    assert success is True
    assert "applied" in msg.lower()
    assert (sample_worktree / "src" / "auth.py").read_text() == "SECRET_KEY = None\n"


def test_diff_policy_rejects_disallowed_paths(sample_worktree):
    policy = DiffPolicy(disallowed_patterns=[".env*", "*.pem", "secrets/*"])
    patch = """--- a/.env
+++ b/.env
@@ -1 +1 @@
-SECRET=123
+SECRET=456
"""
    with pytest.raises(DiffPolicyViolationError) as exc:
        policy.validate_patch(patch, sample_worktree)
    assert "disallowed" in str(exc.value).lower()


def test_diff_policy_rejects_too_many_changed_files(sample_worktree):
    policy = DiffPolicy(max_changed_files=2)
    patch = """--- a/f1.txt
+++ b/f1.txt
@@ -1 +1 @@
-1
+2
--- a/f2.txt
+++ b/f2.txt
@@ -1 +1 @@
-1
+2
--- a/f3.txt
+++ b/f3.txt
@@ -1 +1 @@
-1
+2
"""
    with pytest.raises(DiffPolicyViolationError) as exc:
        policy.validate_patch(patch, sample_worktree)
    assert "exceeds maximum" in str(exc.value).lower()


def test_inspect_diff(sample_worktree):
    import subprocess

    base_sha = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=sample_worktree, capture_output=True, text=True, check=True
    ).stdout.strip()

    (sample_worktree / "src" / "main.py").write_text("line 1\nmodified line 2\n")
    diff = inspect_diff(sample_worktree, base_sha)
    assert "modified line 2" in diff
