"""Workspace Git inspection is restricted to fixed, read-only adapter actions."""

from __future__ import annotations

from pathlib import Path

import pytest

from autofix_os.repository import git_adapter


@pytest.mark.parametrize(
    ("action", "expected"),
    [
        ("status", ["--no-pager", "status", "--short", "--branch"]),
        ("diff-stat", ["--no-pager", "diff", "--stat"]),
        ("diff", ["--no-pager", "diff", "--no-ext-diff", "--", "."]),
        ("head", ["--no-pager", "log", "-1", "--oneline", "--decorate"]),
    ],
)
def test_workspace_git_action_uses_fixed_read_only_argv(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    action: str,
    expected: list[str],
) -> None:
    captured: dict[str, object] = {}
    monkeypatch.setattr(git_adapter, "assert_safe_git_config", lambda path: None)

    def fake_run(args, cwd, timeout=30, text=True):  # noqa: ANN001
        captured.update(args=args, cwd=cwd, timeout=timeout, text=text)
        return "git output\n"

    monkeypatch.setattr(git_adapter, "_run", fake_run)

    assert git_adapter.run_workspace_git_action(tmp_path, action) == "git output\n"
    assert captured == {
        "args": expected,
        "cwd": tmp_path,
        "timeout": 8,
        "text": True,
    }


def test_workspace_git_action_rejects_unknown_action_without_spawning(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(git_adapter, "assert_safe_git_config", lambda path: None)

    def unexpected_run(*args, **kwargs):  # noqa: ANN001, ANN002
        raise AssertionError("unsupported action must not spawn Git")

    monkeypatch.setattr(git_adapter, "_run", unexpected_run)

    with pytest.raises(ValueError, match="unsupported workspace Git action"):
        git_adapter.run_workspace_git_action(tmp_path, "status; touch /tmp/pwned")


