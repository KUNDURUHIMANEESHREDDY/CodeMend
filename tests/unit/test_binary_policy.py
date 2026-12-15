"""Binary detection must look at the bytes, not at the file name.

Git decides that a file is binary by looking for a NUL byte, so a file whose
bytes are ``b"\\x80\\x81\\x82"`` is rendered as text and slips through a check
that only reads the diff. The policy therefore reads the changed files'
bytes: an opaque blob must not pass as a reviewable change, whatever it is
called.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from autofix_os.patching.diff_policy import DiffPolicy, DiffPolicyViolationError
from autofix_os.security.binary_policy import binary_content_violation, looks_binary

BINARY_BYTES = b"\x80\x81\x82"


def test_binary_bytes_behind_a_text_name_are_rejected(tmp_path: Path) -> None:
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (worktree / "data.py").write_bytes(BINARY_BYTES)

    violation = binary_content_violation(
        worktree,
        ["data.py"],
        allow_binary_changes=False,
        allowed_extensions=(),
    )

    assert violation is not None
    assert "data.py" in violation


def test_the_diff_policy_rejects_a_text_named_binary_file(tmp_path: Path) -> None:
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (worktree / "data.py").write_bytes(BINARY_BYTES)
    policy = DiffPolicy()
    diff = "--- a/data.py\n+++ b/data.py\n@@ -1 +1 @@\n-x = 1\n+\x80\x81\x82\n"

    with pytest.raises(DiffPolicyViolationError, match="binary"):
        policy.validate_patch(diff, worktree=worktree)


def test_an_allowed_binary_extension_may_pass(tmp_path: Path) -> None:
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (worktree / "data.dat").write_bytes(BINARY_BYTES)
    policy = DiffPolicy(allow_binary_changes=True, allowed_binary_extensions=[".dat"])
    diff = "--- a/data.dat\n+++ b/data.dat\n@@ -1 +1 @@\n-x = 1\n+\x80\x81\x82\n"

    assert policy.validate_patch(diff, worktree=worktree)[0] is True


def test_a_text_file_is_not_binary(tmp_path: Path) -> None:
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (worktree / "app.py").write_text("x = 1\n", encoding="utf-8")

    assert (
        binary_content_violation(
            worktree,
            ["app.py"],
            allow_binary_changes=False,
            allowed_extensions=(),
        )
        is None
    )
    assert looks_binary(b"x = 1\n") is False
    assert looks_binary(BINARY_BYTES) is True
