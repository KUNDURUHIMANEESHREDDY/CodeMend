"""The cleanup of test-run artifacts must never leave the graded worktree.

The baseline pytest run happens in the worktree that is graded afterwards, so
the engine deletes the files the run left behind. Candidate code runs during
that pytest run and can create entries with surprising names; the host-side
cleanup must therefore parse Git's unquoted ``-z`` output and refuse anything
that is not a plain relative path inside the worktree.
"""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

from autofix_os.config.schema import AutoFixConfig
from autofix_os.scanners.broker import ExecutionResult
from autofix_os.verification import engine as engine_module


def _engine(tmp_path: Path) -> engine_module.VerificationEngine:
    return engine_module.VerificationEngine(
        AutoFixConfig(), tmp_path / "artifacts", tmp_path / "worktrees"
    )


def _status(stdout: str) -> ExecutionResult:
    return ExecutionResult(0, stdout, "", False, 0.01, ["git", "status"])


def test_untracked_paths_rejects_traversal_and_absolute_entries(
    tmp_path: Path, monkeypatch
) -> None:
    worktree = tmp_path / "wt"
    worktree.mkdir()
    entries = [
        "?? good.txt",
        "?? ../escape.txt",
        "?? sub/../../escape2.txt",
        "?? nested/ok.txt",
        "",
    ]
    expected = {"good.txt", "nested/ok.txt"}
    if os.name != "nt":
        # A drive-letter path is only absolute on Windows; on POSIX the colon
        # is an ordinary filename character inside the worktree.
        entries.insert(3, "?? C:/Windows/escape3.txt")
        expected.add("C:/Windows/escape3.txt")
    output = "\0".join(entries)
    monkeypatch.setattr(engine_module, "run_command", lambda *a, **k: _status(output))

    paths = engine_module.VerificationEngine._untracked_paths(worktree)

    assert paths == expected


def test_cleanup_does_not_follow_a_symlink_out_of_the_worktree(
    tmp_path: Path, monkeypatch
) -> None:
    worktree = tmp_path / "wt"
    worktree.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("keep me", encoding="utf-8")
    link = worktree / "link.txt"
    try:
        link.symlink_to(outside)
    except OSError:
        import pytest

        pytest.skip("creating symlinks requires a privilege this host does not grant")

    engine = _engine(tmp_path)
    calls = {"n": 0}

    def _untracked(wt: Path) -> set[str]:
        calls["n"] += 1
        return {"link.txt"} if calls["n"] > 1 else set()

    monkeypatch.setattr(engine, "_pytest_run", lambda wt, timeout=None: SimpleNamespace())
    monkeypatch.setattr(engine, "_untracked_paths", _untracked)

    engine._pytest_run_clean(worktree)

    assert outside.read_text(encoding="utf-8") == "keep me"
    assert not os.path.lexists(link)
