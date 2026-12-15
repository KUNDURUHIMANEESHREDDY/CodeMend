"""Integration tests for `autofix github publish`.

These tests are offline and deterministic. A real Git repository is created in
``tmp_path`` with a local bare remote (``file://`` URL) as ``origin``, and a
fake ``gh`` executable is written to a temporary directory and prepended to
``PATH``. Real ``git`` runs for the clone/apply/commit/push path, so the
assertions are about real repository state (refs in the bare remote), not
about a mock's intent. ``gh`` is simulated so no network call is possible.

Covered: push target and argv, no push to the default branch, PR creation argv
and body contents, the draft flag, both idempotency layers (durable key and an
already-open PR on the remote), gate failures producing zero subprocess side
effects, branch-conflict handling without a force push, and redaction.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from autofix_os.application.github_service import PUBLISH_SCOPE, GitHubService
from autofix_os.artifacts.registry import compute_sha256
from autofix_os.config.schema import AutoFixConfig, GitHubConfig
from autofix_os.db.models import (
    AnalysisRun,
    Artifact,
    Base,
    Finding,
    IdempotencyKey,
    Patch,
    PatchArtifact,
    RepairAttempt,
    Repository,
    VerificationCheck,
)
from autofix_os.domain.errors import (
    AuthenticationError,
    PolicyViolationError,
    VerificationFailureError,
)
from autofix_os.domain.exit_codes import ExitCode
from autofix_os.github.runner import RecordingCommandRunner, SubprocessRunner

HEAD_BRANCH = "autofix/fix-deadbeef"
PR_URL = "https://github.com/acme/demo/pull/17"

_FAKE_GH_TEMPLATE = '''\
import json
import os
import sys

LOG = {log!r}
STATE = {state!r}
FAIL = {fail!r}


def _record(argv):
    with open(LOG, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(argv) + "\\n")


def main():
    argv = sys.argv[1:]
    _record(argv)
    if argv[:1] == ["--version"]:
        print("gh version 9.9.9 (fake)")
        return 0
    if argv[:2] == ["pr", "list"]:
        data = []
        if os.path.exists(STATE):
            with open(STATE, encoding="utf-8") as handle:
                data = json.load(handle)
        print(json.dumps(data))
        return 0
    if argv[:2] == ["pr", "create"]:
        if os.path.exists(FAIL):
            with open(FAIL, encoding="utf-8") as handle:
                print(handle.read().strip(), file=sys.stderr)
            return 1
        print({url!r})
        return 0
    print("unsupported fake gh invocation: " + repr(argv), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
'''


def _run(args: Sequence[str], *, cwd: Path | None = None, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(args),
        cwd=str(cwd) if cwd is not None else None,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=check,
    )


class FakeGitHub:
    """A fake ``gh`` executable plus the files that drive its behaviour."""

    def __init__(self, root: Path) -> None:
        self.bin_dir = root / "fake_bin"
        self.bin_dir.mkdir(parents=True, exist_ok=True)
        self.log_path = root / "gh_calls.jsonl"
        self.state_path = root / "pr_state.json"
        self.fail_path = root / "pr_fail.txt"
        script = _FAKE_GH_TEMPLATE.format(
            log=str(self.log_path), state=str(self.state_path), fail=str(self.fail_path), url=PR_URL
        )
        (self.bin_dir / "gh_fake.py").write_text(script, encoding="utf-8")
        # The shim must be named "gh" and be executable on POSIX: the
        # GitHub runners ship a real gh, so a Windows-only ".cmd" shim is
        # bypassed and the real (unauthenticated) gh is invoked instead.
        if os.name == "nt":
            self.command = self.bin_dir / "gh.cmd"
            self.command.write_text('@echo off\r\npython "%~dp0gh_fake.py" %*\r\n', encoding="ascii")
        else:
            self.command = self.bin_dir / "gh"
            self.command.write_text(
                f"""#!/bin/sh
exec {shlex.quote(sys.executable)} {shlex.quote(str(self.bin_dir / "gh_fake.py"))} "$@"
""",
                encoding="utf-8",
            )
            self.command.chmod(0o755)

    def activate(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("PATH", f"{self.bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")

    def calls(self) -> list[list[str]]:
        if not self.log_path.exists():
            return []
        return [json.loads(line) for line in self.log_path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def pr_creates(self) -> list[list[str]]:
        return [call for call in self.calls() if call[:2] == ["pr", "create"]]

    def fail_with(self, message: str) -> None:
        self.fail_path.write_text(message, encoding="utf-8")

    def existing_pull_request(self, *, url: str = PR_URL, number: int = 17) -> None:
        self.state_path.write_text(
            json.dumps(
                [
                    {
                        "url": url,
                        "number": number,
                        "isDraft": True,
                        "headRefName": HEAD_BRANCH,
                        "baseRefName": "main",
                    }
                ]
            ),
            encoding="utf-8",
        )


def _arg_value(argv: Sequence[str], flag: str) -> str | None:
    for index, token in enumerate(argv):
        if token == flag and index + 1 < len(argv):
            return argv[index + 1]
    return None


@pytest.fixture()
def db(tmp_path: Path) -> Any:
    engine = create_engine(f"sqlite:///{(tmp_path / 'integration-publish.db').as_posix()}", future=True)
    Base.metadata.create_all(engine)
    session: Session = sessionmaker(bind=engine, future=True)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


class RepoFixture:
    """A user worktree, its local bare origin, and a verified patch."""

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

        (self.work / "app.py").write_text("x = 2\n", encoding="utf-8")
        self.patch = _run(["git", "diff"], cwd=self.work).stdout
        _run(["git", "checkout", "--", "app.py"], cwd=self.work)

    # -- state probes ------------------------------------------------------

    def bare_ref(self, ref: str) -> str | None:
        result = _run(["git", "--git-dir", str(self.bare), "rev-parse", "--verify", ref], check=False)
        return result.stdout.strip() if result.returncode == 0 else None

    def bare_refs(self) -> list[str]:
        out = _run(["git", "--git-dir", str(self.bare), "for-each-ref", "--format=%(refname)"]).stdout
        return [line.strip() for line in out.splitlines() if line.strip()]

    def work_status(self) -> str:
        return _run(["git", "status", "--porcelain"], cwd=self.work).stdout.strip()

    def work_branches(self) -> list[str]:
        out = _run(["git", "branch", "--format=%(refname:short)"], cwd=self.work).stdout
        return [line.strip() for line in out.splitlines() if line.strip()]


def seed_verified_run(
    db: Session,
    tmp_path: Path,
    repo_root: RepoFixture,
    *,
    attempt_status: str = "verified",
    work_branch: str = HEAD_BRANCH,
    finding_title: str = "Insecure default",
    base_sha: str | None = None,
    artifact_base_sha: str | None = None,
    changed_files: tuple[str, ...] = ("app.py",),
    result_summary: str = "Verified repair for Insecure default",
    checks: tuple[tuple[str, str], ...] = (
        ("syntax", "passed"),
        ("origin_scanner_rescan", "passed"),
        ("secrets_scan", "passed"),
    ),
    with_patch_artifact: bool = True,
) -> Any:
    base = base_sha or repo_root.base_sha
    repo = Repository(
        provider="github",
        display_name="acme/demo",
        canonical_location=str(repo_root.work),
        default_branch="main",
    )
    db.add(repo)
    db.flush()
    run = AnalysisRun(repository_id=repo.id, base_commit_sha=base, status="succeeded", run_type="autofix")
    db.add(run)
    db.flush()
    finding = Finding(
        repository_id=repo.id,
        analysis_run_id=run.id,
        fingerprint="fp-primary",
        category="code_quality",
        rule_id="R1",
        title=finding_title,
        severity="high",
        confidence="high",
        status="repaired",
        source_scanner="ruff",
    )
    db.add(finding)
    db.flush()
    attempt = RepairAttempt(
        finding_id=finding.id,
        analysis_run_id=run.id,
        base_commit_sha=base,
        work_branch=work_branch,
        status=attempt_status,
        result_summary=result_summary,
    )
    db.add(attempt)
    db.flush()
    db.add(
        Patch(
            repair_attempt_id=attempt.id,
            diff=repo_root.patch,
            changed_files=json.dumps(list(changed_files)),
            validation_status="applied_in_sandbox",
        )
    )
    artifact_id: str | None = None
    if with_patch_artifact:
        artifact_dir = tmp_path / "artifacts"
        artifact_dir.mkdir(parents=True, exist_ok=True)
        artifact_file = artifact_dir / "verified_patch.txt"
        artifact_file.write_text(repo_root.patch, encoding="utf-8")
        artifact = Artifact(
            analysis_run_id=run.id,
            repair_attempt_id=attempt.id,
            artifact_type="verified_patch",
            path=str(artifact_file),
            checksum_sha256=compute_sha256(repo_root.patch),
            size_bytes=len(repo_root.patch.encode("utf-8")),
        )
        db.add(artifact)
        db.flush()
        artifact_id = artifact.id
    db.add(
        PatchArtifact(
            repair_attempt_id=attempt.id,
            content_hash=compute_sha256(repo_root.patch),
            changed_files=json.dumps(list(changed_files)),
            diff_ref=artifact_id,
            base_commit_sha=artifact_base_sha if artifact_base_sha is not None else base,
            status="verified",
        )
    )
    for check_type, status in checks:
        db.add(
            VerificationCheck(
                repair_attempt_id=attempt.id,
                check_type=check_type,
                command_or_rule=f"{check_type} command",
                status=status,
                exit_code=0 if status == "passed" else None,
            )
        )
    db.commit()
    return run


def make_service(
    tmp_path: Path,
    *,
    recorder: RecordingCommandRunner | None = None,
    config: AutoFixConfig | None = None,
) -> tuple[GitHubService, RecordingCommandRunner]:
    command_runner = recorder if recorder is not None else RecordingCommandRunner(delegate=SubprocessRunner())
    service = GitHubService(
        config if config is not None else AutoFixConfig(),
        tmp_path / "data",
        runner=command_runner,
        work_dir=tmp_path / "worktrees",
    )
    return service, command_runner


# ---------------------------------------------------------------------------


def test_publish_pushes_dedicated_branch_and_opens_draft_pr(
    db: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeGitHub(tmp_path)
    fake.activate(monkeypatch)
    repo_root = RepoFixture(tmp_path)
    run = seed_verified_run(db, tmp_path, repo_root)
    service, recorder = make_service(tmp_path)

    status_before = repo_root.work_status()
    branches_before = repo_root.work_branches()

    payload = service.publish_pull_request(db, run.id, draft=True)

    assert payload["status"] == "published"
    assert payload["existing"] is False
    assert payload["pushed"] is True
    assert payload["branch"] == HEAD_BRANCH
    assert payload["base_branch"] == "main"
    assert payload["draft"] is True
    assert payload["pr_url"] == PR_URL
    assert payload["pr_number"] == 17
    assert payload["base_sha"] == repo_root.base_sha
    assert payload["changed_files"] == ["app.py"]

    # The dedicated branch exists on the bare remote at exactly the pushed commit.
    assert repo_root.bare_ref(f"refs/heads/{HEAD_BRANCH}") == payload["commit_sha"]
    # The default branch was never moved.
    assert repo_root.bare_ref("refs/heads/main") == repo_root.base_sha
    assert sorted(repo_root.bare_refs()) == sorted([f"refs/heads/{HEAD_BRANCH}", "refs/heads/main"])

    # Only the dedicated branch was pushed, without force.
    pushes = recorder.calls_for("git", subcommand=("push",))
    assert len(pushes) == 1
    push_argv = pushes[0].argv
    assert f"refs/heads/{HEAD_BRANCH}:refs/heads/{HEAD_BRANCH}" in push_argv
    assert not any(token in ("--force", "-f", "--force-with-lease") for token in push_argv)
    assert not any(token.startswith("+") for token in push_argv if "refs/heads/" in token)

    # gh pr create argv: explicit head/base, draft, title and body.
    creates = recorder.calls_for("gh", subcommand=("pr", "create"))
    assert len(creates) == 1
    create_argv = creates[0].argv
    assert _arg_value(create_argv, "--head") == HEAD_BRANCH
    assert _arg_value(create_argv, "--base") == "main"
    assert _arg_value(create_argv, "--repo") == "acme/demo"
    assert "--draft" in create_argv
    body = _arg_value(create_argv, "--body") or ""
    assert repo_root.base_sha in body
    assert "app.py" in body
    assert "### Verification matrix" in body
    assert "### Checks not run" in body
    assert "### Residual risk" in body
    assert "does not prove that the repository is bug-free" in body
    assert "Auto-merge: disabled" in body
    title = _arg_value(create_argv, "--title") or ""
    assert title.startswith("CodeMend: verified repair for ")

    # The fake gh really executed.
    assert fake.pr_creates()

    # The user's active worktree is untouched and gained no branch.
    assert repo_root.work_status() == status_before == ""
    assert repo_root.work_branches() == branches_before
    assert (repo_root.work / "app.py").read_text(encoding="utf-8") == "x = 1\n"
    assert not any(branch.startswith("autofix/") for branch in repo_root.work_branches())


def test_second_publish_is_idempotent_and_creates_no_duplicate(
    db: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeGitHub(tmp_path)
    fake.activate(monkeypatch)
    repo_root = RepoFixture(tmp_path)
    run = seed_verified_run(db, tmp_path, repo_root)
    service, recorder = make_service(tmp_path)

    first = service.publish_pull_request(db, run.id, draft=True)
    assert first["status"] == "published"
    assert len(recorder.calls_for("gh", subcommand=("pr", "create"))) == 1

    calls_after_first = len(recorder.calls)
    second = service.publish_pull_request(db, run.id, draft=True)

    assert second["status"] == "existing"
    assert second["existing"] is True
    assert second["pr_url"] == PR_URL
    assert second["commit_sha"] == first["commit_sha"]
    assert second["body"] == first["body"]
    # Durable idempotency short-circuits before any subprocess.
    assert len(recorder.calls) == calls_after_first
    assert len(fake.pr_creates()) == 1
    stored = db.query(IdempotencyKey).filter(IdempotencyKey.scope == PUBLISH_SCOPE).all()
    assert len(stored) == 1
    assert stored[0].result_ref is not None


def test_existing_open_pr_on_remote_is_returned_not_duplicated(
    db: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeGitHub(tmp_path)
    fake.activate(monkeypatch)
    repo_root = RepoFixture(tmp_path)
    run = seed_verified_run(db, tmp_path, repo_root)
    fake.existing_pull_request(url="https://github.com/acme/demo/pull/5", number=5)
    service, recorder = make_service(tmp_path)

    payload = service.publish_pull_request(db, run.id, draft=True)

    assert payload["status"] == "existing"
    assert payload["pr_url"] == "https://github.com/acme/demo/pull/5"
    assert payload["pr_number"] == 5
    assert payload["pushed"] is True  # the branch was new; only the PR already existed
    assert recorder.calls_for("gh", subcommand=("pr", "create")) == []
    assert [call for call in fake.calls() if call[:2] == ["pr", "list"]]


def test_branch_conflict_is_rejected_without_force_push(
    db: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeGitHub(tmp_path)
    fake.activate(monkeypatch)
    repo_root = RepoFixture(tmp_path)
    run = seed_verified_run(db, tmp_path, repo_root)
    # The remote already has the repair branch at a different commit.
    _run(["git", "--git-dir", str(repo_root.bare), "update-ref", f"refs/heads/{HEAD_BRANCH}", repo_root.base_sha])
    service, recorder = make_service(tmp_path)

    with pytest.raises(VerificationFailureError):
        service.publish_pull_request(db, run.id, draft=True)

    assert repo_root.bare_ref(f"refs/heads/{HEAD_BRANCH}") == repo_root.base_sha
    assert recorder.calls_for("git", subcommand=("push",)) == []
    assert recorder.calls_for("gh", subcommand=("pr", "create")) == []
    assert fake.pr_creates() == []


def test_gate_failure_has_zero_side_effects(
    db: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeGitHub(tmp_path)
    fake.activate(monkeypatch)
    repo_root = RepoFixture(tmp_path)
    run = seed_verified_run(db, tmp_path, repo_root, attempt_status="rejected")
    service, recorder = make_service(tmp_path)

    with pytest.raises(VerificationFailureError):
        service.publish_pull_request(db, run.id, draft=True)

    assert recorder.calls == []
    assert fake.calls() == []
    assert f"refs/heads/{HEAD_BRANCH}" not in repo_root.bare_refs()
    assert repo_root.bare_ref("refs/heads/main") == repo_root.base_sha


def test_disallowed_repository_has_zero_side_effects(
    db: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeGitHub(tmp_path)
    fake.activate(monkeypatch)
    repo_root = RepoFixture(tmp_path)
    run = seed_verified_run(db, tmp_path, repo_root)
    service, recorder = make_service(
        tmp_path, config=AutoFixConfig(github=GitHubConfig(allowed_repositories=["other/repo"]))
    )

    with pytest.raises(PolicyViolationError):
        service.publish_pull_request(db, run.id, draft=True)

    assert recorder.calls == []
    assert fake.calls() == []


def test_draft_false_omits_draft_flag(
    db: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeGitHub(tmp_path)
    fake.activate(monkeypatch)
    repo_root = RepoFixture(tmp_path)
    run = seed_verified_run(db, tmp_path, repo_root)
    service, recorder = make_service(
        tmp_path, config=AutoFixConfig(github=GitHubConfig(default_draft_pr=False))
    )

    payload = service.publish_pull_request(db, run.id, draft=False)

    assert payload["draft"] is False
    create_argv = recorder.calls_for("gh", subcommand=("pr", "create"))[0].argv
    assert "--draft" not in create_argv
    body = _arg_value(create_argv, "--body") or ""
    assert "Draft pull request: no" in body


def test_secret_in_finding_title_is_redacted_from_pr_body(
    db: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeGitHub(tmp_path)
    fake.activate(monkeypatch)
    repo_root = RepoFixture(tmp_path)
    secret = "ghp_" + "B" * 40
    run = seed_verified_run(
        db,
        tmp_path,
        repo_root,
        finding_title=f"leak \x1b[31m{secret}\x1b[0m",
        result_summary=f"Verified repair while handling \x1b[31m{secret}\x1b[0m",
    )
    service, recorder = make_service(tmp_path)

    payload = service.publish_pull_request(db, run.id, draft=True)

    body = payload["body"]
    assert secret not in body
    assert "\x1b" not in body
    assert "[REDACTED]" in body
    assert secret not in payload["title"]
    assert "[REDACTED]" in payload["title"]
    recorded_body = _arg_value(recorder.calls_for("gh", subcommand=("pr", "create"))[0].argv, "--body") or ""
    assert secret not in recorded_body
    assert "[REDACTED]" in recorded_body


def test_gh_auth_failure_maps_to_exit_code_7(
    db: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeGitHub(tmp_path)
    fake.activate(monkeypatch)
    repo_root = RepoFixture(tmp_path)
    run = seed_verified_run(db, tmp_path, repo_root)
    fake.fail_with("authentication failed: not logged in. run 'gh auth login'")
    service, recorder = make_service(tmp_path)

    with pytest.raises(AuthenticationError) as excinfo:
        service.publish_pull_request(db, run.id, draft=True)

    assert excinfo.value.exit_code == ExitCode.AUTH_OR_PROVIDER_FAILURE
    assert "not logged in" in str(excinfo.value)
    # The create was attempted exactly once and failed; no URL was produced and
    # no idempotency record was written, so a retry still creates one PR.
    assert len(recorder.calls_for("gh", subcommand=("pr", "create"))) == 1
    assert len(fake.pr_creates()) == 1
    assert db.query(IdempotencyKey).filter(IdempotencyKey.scope == PUBLISH_SCOPE).count() == 0


def test_unreachable_remote_maps_to_provider_failure(
    db: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    FakeGitHub(tmp_path).activate(monkeypatch)
    repo_root = RepoFixture(tmp_path)
    missing = (tmp_path / "missing-remote.git").as_uri()
    _run(["git", "remote", "set-url", "origin", missing], cwd=repo_root.work)
    run = seed_verified_run(db, tmp_path, repo_root)
    service, _ = make_service(tmp_path)

    with pytest.raises(AuthenticationError) as excinfo:
        service.publish_pull_request(db, run.id, draft=True)

    assert excinfo.value.exit_code == ExitCode.AUTH_OR_PROVIDER_FAILURE

def test_remote_base_advance_marks_the_patch_stale_and_refuses_publication(
    db: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S4: a patch verified against an old remote base must not be published.

    The verification engine compares against local ``HEAD``; only a remote
    revalidation can see that the base branch advanced after verification.
    """
    fake = FakeGitHub(tmp_path)
    fake.activate(monkeypatch)
    repo_root = RepoFixture(tmp_path)
    run = seed_verified_run(db, tmp_path, repo_root)

    # The base branch advances on the remote after verification.
    _run(["git", "checkout", "-q", "-b", "advance"], cwd=repo_root.work)
    (repo_root.work / "app.py").write_text("x = 99\n", encoding="utf-8")
    _run(["git", "commit", "-q", "-am", "advance remote base"], cwd=repo_root.work)
    advanced_sha = _run(["git", "rev-parse", "HEAD"], cwd=repo_root.work).stdout.strip()
    assert advanced_sha != repo_root.base_sha
    _run(["git", "push", "-q", "origin", "HEAD:refs/heads/main"], cwd=repo_root.work)
    assert repo_root.bare_ref("refs/heads/main") == advanced_sha

    service, recorder = make_service(tmp_path)

    with pytest.raises(VerificationFailureError) as excinfo:
        service.publish_pull_request(db, run.id, draft=True)

    message = str(excinfo.value)
    assert "stale" in message
    assert repo_root.base_sha in message
    assert advanced_sha in message
    assert excinfo.value.exit_code == ExitCode.REPAIR_UNVERIFIED_OR_REJECTED

    # Nothing left the machine: no repair branch, no push, no PR.
    assert f"refs/heads/{HEAD_BRANCH}" not in repo_root.bare_refs()
    assert recorder.calls_for("git", subcommand=("push",)) == []
    assert fake.pr_creates() == []


def test_publish_preserves_binary_file_byte_exact(
    db: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Binary file content survives materialization byte-exact.

    The old code restored every tracked file via ``git show`` + ``.encode("utf-8")``,
    which corrupts binary bytes. The refactored path uses BlobRestorer which
    writes raw bytes via ``write_bytes`` and only restores changed_files.
    """
    fake = FakeGitHub(tmp_path)
    fake.activate(monkeypatch)

    work = tmp_path / "work"
    bare = tmp_path / "origin.git"
    work.mkdir(parents=True)
    bare.mkdir(parents=True)
    _run(["git", "init", "--bare", "-q", str(bare)])
    _run(["git", "init", "-q"], cwd=work)
    _run(["git", "config", "user.email", "dev@example.com"], cwd=work)
    _run(["git", "config", "user.name", "Dev"], cwd=work)
    _run(["git", "config", "commit.gpgsign", "false"], cwd=work)

    binary_content = b"\x00\x01\x02\xff\xfe\xfd"
    (work / "data.bin").write_bytes(binary_content)
    _run(["git", "add", "-A"], cwd=work)
    _run(["git", "commit", "-q", "-m", "initial"], cwd=work)
    base_sha = _run(["git", "rev-parse", "HEAD"], cwd=work).stdout.strip()
    _run(["git", "remote", "add", "origin", bare.as_uri()], cwd=work)
    _run(["git", "push", "-q", "origin", "HEAD:refs/heads/main"], cwd=work)
    _run(["git", "--git-dir", str(bare), "symbolic-ref", "HEAD", "refs/heads/main"])

    # Modify the binary file, capture a binary patch, then revert to base.
    modified = bytearray(binary_content)
    modified[0] = 0xAA
    (work / "data.bin").write_bytes(bytes(modified))
    patch_result = subprocess.run(
        ["git", "diff", "--binary"], cwd=work, capture_output=True, check=True
    )
    patch = patch_result.stdout.decode("utf-8")
    _run(["git", "checkout", "--", "data.bin"], cwd=work)

    class _Repo:
        def __init__(self, work: Path, base_sha: str, patch: str) -> None:
            self.work = work
            self.base_sha = base_sha
            self.patch = patch

    run = seed_verified_run(db, tmp_path, _Repo(work, base_sha, patch), changed_files=("data.bin",))

    service, recorder = make_service(tmp_path)
    payload = service.publish_pull_request(db, run.id, draft=True)

    assert payload["status"] == "published"
    assert payload["pushed"] is True

    # The pushed commit's data.bin must match the modified content byte-exact.
    pushed_sha = payload["commit_sha"]
    cat_file = subprocess.run(
        ["git", "--git-dir", str(bare), "cat-file", "-p", f"{pushed_sha}:data.bin"],
        capture_output=True,
        check=True,
    )
    assert cat_file.stdout == bytes(modified)

    # No ls-tree over all tracked files: only cat-file for changed files.
    git_calls = [c.argv for c in recorder.calls_for("git")]
    assert not any(argv[1:3] == ("ls-tree", "-r") for argv in git_calls)
    cat_calls = [argv for argv in git_calls if argv[1:3] == ("cat-file", "-p")]
    assert any(argv[3] == "HEAD:data.bin" for argv in cat_calls)
