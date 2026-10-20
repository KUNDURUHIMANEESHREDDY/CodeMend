"""The publication gate must refuse what it cannot verify.

The remote in these tests is a LOCAL bare repository: no network, no GitHub.
Two things are proven here:

* a remote whose base branch moved is stale, and an unreadable remote is a
  refusal -- both are decided before anything is pushed;
* a remote URL is never handed to git in a way that turns it into an option:
  a URL that starts with "-" is refused, and the URL is passed after "--".
"""

from __future__ import annotations

import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest

from autofix_os.domain.errors import AutoFixError, PolicyViolationError, VerificationFailureError
from autofix_os.github.publish import GitHubPublisher, PublishRequest
from autofix_os.github.runner import (
    CommandResult,
    RecordingCommandRunner,
    SubprocessRunner,
)


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True
    )
    return proc.stdout


@pytest.fixture()
def local_remote(tmp_path: Path) -> tuple[Path, Path]:
    """A local bare remote plus the source repository that pushes to it."""
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--bare", "-q", str(remote)], check=True)
    source = tmp_path / "source"
    source.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=source, check=True)
    _git(source, "config", "user.email", "test@test.com")
    _git(source, "config", "user.name", "Tester")
    (source / "app.py").write_text("x = 1\n", encoding="utf-8")
    _git(source, "add", ".")
    _git(source, "commit", "-qm", "seed")
    _git(source, "branch", "-M", "main")
    _git(source, "remote", "add", "origin", str(remote))
    _git(source, "push", "-q", "origin", "main")
    return remote, source


def _request(source: Path, base_sha: str) -> PublishRequest:
    return PublishRequest(
        run_id="run-1",
        attempt_id="attempt-1",
        repo_path=source,
        repository_slug="acme/demo",
        base_sha=base_sha,
        base_branch="main",
        head_branch="autofix/fix-1",
        patch_diff="",
        changed_files=("app.py",),
        finding_ids=(),
        finding_titles=(),
        summary="",
        draft=False,
        checks=(),
    )


def _publisher(tmp_path: Path, runner: object | None = None) -> GitHubPublisher:
    return GitHubPublisher(
        runner if runner is not None else SubprocessRunner(),
        gh_command=["gh"],
        work_dir=tmp_path / "work",
    )


def test_the_base_is_revalidated_against_a_local_bare_remote(
    local_remote: tuple[Path, Path], tmp_path: Path
) -> None:
    remote, source = local_remote
    base_sha = _git(source, "rev-parse", "HEAD").strip()
    clone_dir = tmp_path / "clone"
    clone_dir.mkdir()

    # The remote still points at the verified base: nothing to refuse.
    _publisher(tmp_path)._revalidate_remote_base(  # noqa: SLF001 - the gate itself
        clone_dir, _request(source, base_sha), str(remote)
    )


def test_a_moved_remote_base_is_stale(
    local_remote: tuple[Path, Path], tmp_path: Path
) -> None:
    remote, source = local_remote
    base_sha = _git(source, "rev-parse", "HEAD").strip()
    clone_dir = tmp_path / "clone"
    clone_dir.mkdir()

    # The remote base advances after verification.
    (source / "app.py").write_text("x = 2\n", encoding="utf-8")
    _git(source, "commit", "-qam", "second")
    _git(source, "push", "-q", "origin", "main")

    with pytest.raises(VerificationFailureError) as excinfo:
        _publisher(tmp_path)._revalidate_remote_base(  # noqa: SLF001 - the gate itself
            clone_dir, _request(source, base_sha), str(remote)
        )

    message = str(excinfo.value)
    assert "moved" in message, message
    assert "stale" in message, message


def test_an_unreadable_remote_is_refused(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    clone_dir = tmp_path / "clone"
    clone_dir.mkdir()
    missing = tmp_path / "not-a-remote"

    with pytest.raises(AutoFixError) as excinfo:
        _publisher(tmp_path)._revalidate_remote_base(  # noqa: SLF001 - the gate itself
            clone_dir, _request(source, "a" * 40), str(missing)
        )

    assert "revalidated" in str(excinfo.value).lower()


def test_a_remote_url_that_looks_like_an_option_is_refused(tmp_path: Path) -> None:
    """A URL starting with "-" is an option to git, not a location."""
    source = tmp_path / "source"
    source.mkdir()

    def responder(
        argv: Sequence[str], cwd: Path | None, timeout: float, input_text: str | None
    ) -> CommandResult:
        if tuple(argv[:3]) == ("git", "remote", "get-url"):
            return CommandResult(
                argv=tuple(argv), returncode=0, stdout="--upload-pack=touch pwned\n"
            )
        return CommandResult(argv=tuple(argv), returncode=0)

    runner = RecordingCommandRunner(responder=responder)
    publisher = GitHubPublisher(runner, gh_command=["gh"], work_dir=tmp_path / "work")

    with pytest.raises(PolicyViolationError) as excinfo:
        publisher._resolve_push_target(_request(source, "a" * 40))  # noqa: SLF001

    assert "option" in str(excinfo.value).lower()


def test_the_remote_url_is_passed_after_an_option_separator(tmp_path: Path) -> None:
    """The URL is passed after "--", so git cannot read it as an option."""
    source = tmp_path / "source"
    source.mkdir()
    url = "https://example.invalid/acme/demo.git"

    def responder(
        argv: Sequence[str], cwd: Path | None, timeout: float, input_text: str | None
    ) -> CommandResult:
        if tuple(argv[:2]) == ("git", "ls-remote"):
            return CommandResult(
                argv=tuple(argv), returncode=0, stdout=f"{'b' * 40}\trefs/heads/main\n"
            )
        return CommandResult(argv=tuple(argv), returncode=0)

    runner = RecordingCommandRunner(responder=responder)
    publisher = GitHubPublisher(runner, gh_command=["gh"], work_dir=tmp_path / "work")

    publisher._revalidate_remote_base(  # noqa: SLF001 - the gate itself
        tmp_path, _request(source, "b" * 40), url
    )

    calls = runner.calls_for("git", subcommand=("ls-remote",))
    assert calls, "the remote base must be queried"
    argv = calls[0].argv
    assert "--" in argv, argv
    assert argv.index("--") < argv.index(url), argv
