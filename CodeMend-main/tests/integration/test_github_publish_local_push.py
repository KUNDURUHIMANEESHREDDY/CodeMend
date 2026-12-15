"""The real push path, against a local bare remote.

The publication flow is exercised over REAL git: the repair branch really
lands on a local ``git init --bare`` remote with the expected commit, and the
push is a plain (non-force) push. The ``gh`` CLI is the ONLY stubbed
boundary -- it is answered at the runner's process boundary, so no ``gh``
binary is ever executed and no GitHub account or network call is possible.

What this proves, and what it does not: the clone/apply/commit/push path, the
remote-base revalidation and the branch gates are exercised against real
repository state. GitHub API/PR behaviour and the real ``gh`` CLI are still
unproven.
"""

from __future__ import annotations

import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from autofix_os.domain.errors import PolicyViolationError, VerificationFailureError
from autofix_os.github.publish import (
    GitHubPublisher,
    PublishRequest,
    VerificationRow,
)
from autofix_os.github.runner import CommandResult, SubprocessRunner

HEAD_BRANCH = "autofix/fix-deadbeef"
BASE_BRANCH = "main"
PR_URL = "https://github.com/acme/demo/pull/17"


def _run(
    args: Sequence[str], *, cwd: Path | None = None, check: bool = True
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(args),
        cwd=str(cwd) if cwd is not None else None,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=check,
    )


def _gh_result(argv: Sequence[str]) -> CommandResult:
    """The only stubbed boundary: the ``gh`` CLI."""
    full = [str(part) for part in argv]
    # The publisher invokes the CLI through its configured command, so the
    # argv starts with the program name and the subcommand follows it.
    args = full[1:] if full and full[0] == "gh" else full
    if args[:1] == ["--version"]:
        return CommandResult(
            argv=tuple(full), returncode=0, stdout="gh version 9.9.9 (fake)\n"
        )
    if args[:2] == ["pr", "list"]:
        return CommandResult(argv=tuple(full), returncode=0, stdout="[]\n")
    if args[:2] == ["pr", "create"]:
        return CommandResult(argv=tuple(full), returncode=0, stdout=f"{PR_URL}\n")
    return CommandResult(
        argv=tuple(full),
        returncode=2,
        stderr=f"unsupported gh invocation: {full!r}",
    )


class _RealGitRunner:
    """Runs ``git`` as a real subprocess; answers only the ``gh`` CLI."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, ...]] = []
        self._delegate = SubprocessRunner()

    def run(
        self,
        argv: Sequence[str],
        *,
        cwd: Path | None = None,
        timeout: float = 60.0,
        input_text: str | None = None,
    ) -> CommandResult:
        args = [str(part) for part in argv]
        self.calls.append(tuple(args))
        if args and args[0] == "gh":
            return _gh_result(args)
        return self._delegate.run(args, cwd=cwd, timeout=timeout, input_text=input_text)

    def run_bytes(
        self,
        argv: Sequence[str],
        *,
        cwd: Path | None = None,
        timeout: float = 60.0,
        input_bytes: bytes | None = None,
    ) -> CommandResult:
        args = [str(part) for part in argv]
        self.calls.append(tuple(args))
        if args and args[0] == "gh":
            return _gh_result(args)
        return self._delegate.run_bytes(args, cwd=cwd, timeout=timeout, input_bytes=input_bytes)

    def calls_for(self, program: str) -> list[tuple[str, ...]]:
        return [call for call in self.calls if call and call[0] == program]


class _Repo:
    """A source worktree, its local bare origin, and a verified patch."""

    def __init__(self, root: Path) -> None:
        self.work = root / "work"
        self.bare = root / "origin.git"
        self.work.mkdir(parents=True, exist_ok=True)
        _run(["git", "init", "--bare", "-q", str(self.bare)])
        _run(["git", "init", "-q"], cwd=self.work)
        _run(["git", "config", "user.email", "dev@example.com"], cwd=self.work)
        _run(["git", "config", "user.name", "Dev"], cwd=self.work)
        _run(["git", "config", "commit.gpgsign", "false"], cwd=self.work)
        (self.work / "app.py").write_text("x = 1\n", encoding="utf-8")
        _run(["git", "add", "."], cwd=self.work)
        _run(["git", "commit", "-q", "-m", "initial"], cwd=self.work)
        self.base_sha = _run(["git", "rev-parse", "HEAD"], cwd=self.work).stdout.strip()
        _run(["git", "remote", "add", "origin", self.bare.as_uri()], cwd=self.work)
        _run(["git", "push", "-q", "origin", "HEAD:refs/heads/main"], cwd=self.work)
        _run(["git", "--git-dir", str(self.bare), "symbolic-ref", "HEAD", "refs/heads/main"])

        # The verified patch: the repair the publication will materialise.
        (self.work / "app.py").write_text("x = 2\n", encoding="utf-8")
        self.patch = _run(["git", "diff"], cwd=self.work).stdout
        _run(["git", "checkout", "--", "app.py"], cwd=self.work)

    # -- remote state probes ------------------------------------------------

    def bare_ref(self, ref: str) -> str | None:
        result = _run(
            ["git", "--git-dir", str(self.bare), "rev-parse", "--verify", ref],
            check=False,
        )
        return result.stdout.strip() if result.returncode == 0 else None

    def bare_refs(self) -> list[str]:
        out = _run(
            ["git", "--git-dir", str(self.bare), "for-each-ref", "--format=%(refname)"]
        ).stdout
        return [line.strip() for line in out.splitlines() if line.strip()]

    def bare_file(self, ref: str, path: str) -> str:
        out = _run(["git", "--git-dir", str(self.bare), "show", f"{ref}:{path}"]).stdout
        return out

    def move_remote_base(self) -> str:
        """Advance the remote's base branch: the base the operator verified moved."""
        (self.work / "README.md").write_text("# moved\n", encoding="utf-8")
        _run(["git", "add", "."], cwd=self.work)
        _run(["git", "commit", "-q", "-m", "advance the base"], cwd=self.work)
        _run(["git", "push", "-q", "origin", "HEAD:refs/heads/main"], cwd=self.work)
        return _run(["git", "rev-parse", "HEAD"], cwd=self.work).stdout.strip()


def _request(repo: _Repo, **overrides: Any) -> PublishRequest:
    options: dict[str, Any] = {
        "run_id": "run-00000001",
        "attempt_id": "attempt-00000001",
        "repo_path": repo.work,
        "repository_slug": "acme/demo",
        "base_sha": repo.base_sha,
        "base_branch": BASE_BRANCH,
        "head_branch": HEAD_BRANCH,
        "patch_diff": repo.patch,
        "changed_files": ("app.py",),
        "finding_ids": ("F-001",),
        "finding_titles": ("Unused import",),
        "summary": "Verified repair",
        "draft": True,
        "checks": (VerificationRow("syntax", "passed"),),
    }
    options.update(overrides)
    return PublishRequest(**options)


def _publisher(runner: _RealGitRunner, tmp_path: Path) -> GitHubPublisher:
    return GitHubPublisher(
        runner=runner, gh_command=["gh"], work_dir=tmp_path / "publish"
    )


def test_the_branch_really_lands_on_the_local_bare_remote(tmp_path: Path) -> None:
    """The push is real: the branch and its commit exist on the remote."""
    repo = _Repo(tmp_path)
    runner = _RealGitRunner()

    outcome = _publisher(runner, tmp_path).publish(_request(repo))

    assert outcome.pushed is True
    assert outcome.commit_sha
    assert outcome.pr_url == PR_URL

    # The remote really has the branch, at the commit the outcome names.
    assert f"refs/heads/{HEAD_BRANCH}" in repo.bare_refs()
    remote_sha = repo.bare_ref(f"refs/heads/{HEAD_BRANCH}")
    assert remote_sha == outcome.commit_sha
    # And the commit carries the repaired file, not the pre-repair content.
    assert repo.bare_file(f"refs/heads/{HEAD_BRANCH}", "app.py") == "x = 2\n"

    # The default branch was not touched by the repair.
    assert repo.bare_ref("refs/heads/main") == repo.base_sha


def test_the_push_is_not_a_force_push(tmp_path: Path) -> None:
    """The push argv carries no force: no ``+`` refspec, no ``--force``."""
    repo = _Repo(tmp_path)
    runner = _RealGitRunner()

    _publisher(runner, tmp_path).publish(_request(repo))

    pushes = [call for call in runner.calls_for("git") if call[1] == "push"]
    assert len(pushes) == 1
    argv = pushes[0]
    assert "--force" not in argv
    assert not any(part.startswith("+") for part in argv)
    assert f"refs/heads/{HEAD_BRANCH}:refs/heads/{HEAD_BRANCH}" in argv
    # The remote branch did not exist before the push, so nothing was
    # overwritten.
    assert repo.bare_ref(f"refs/heads/{HEAD_BRANCH}") is not None


def test_the_default_branch_is_refused_before_anything_happens(
    tmp_path: Path,
) -> None:
    """The repair branch may not be the default branch."""
    repo = _Repo(tmp_path)
    runner = _RealGitRunner()

    with pytest.raises(PolicyViolationError) as excinfo:
        _publisher(runner, tmp_path).publish(
            _request(repo, head_branch=BASE_BRANCH, base_branch=BASE_BRANCH)
        )

    assert "default" in str(excinfo.value).lower()
    # Pure validation: no subprocess ran at all.
    assert runner.calls == []
    assert repo.bare_refs() == ["refs/heads/main"]


def test_a_moved_remote_base_is_refused_as_stale(tmp_path: Path) -> None:
    """The remote base moved since verification: the patch is stale."""
    repo = _Repo(tmp_path)
    moved_sha = repo.move_remote_base()
    assert moved_sha != repo.base_sha
    runner = _RealGitRunner()

    with pytest.raises(VerificationFailureError) as excinfo:
        _publisher(runner, tmp_path).publish(_request(repo))

    assert "stale" in str(excinfo.value).lower()
    # Nothing was pushed: the refusal happened before the push.
    assert repo.bare_ref(f"refs/heads/{HEAD_BRANCH}") is None
    assert not [call for call in runner.calls_for("git") if call[1] == "push"]
