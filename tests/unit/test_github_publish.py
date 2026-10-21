"""Unit tests for the verified GitHub publication path.

These tests are hermetic: they use a throwaway SQLite file, a recording command
runner, and never touch the network or a real remote. They prove the *gate*
contract -- in particular that a rejected publication starts no subprocess at
all -- plus the pull-request body/redaction contract.
"""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import sys
from pathlib import Path
from types import SimpleNamespace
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
from autofix_os.domain.errors import AutoFixError, PolicyViolationError, VerificationFailureError
from autofix_os.github.publish import (
    PublishRequest,
    VerificationRow,
    build_pr_body,
    build_pr_title,
    checks_not_run,
    decode_result_ref,
    encode_result_ref,
    escape_markdown_inline,
    github_slug_from_remote,
    validate_base_sha,
    validate_head_branch,
)
from autofix_os.github.runner import (
    RecordingCommandRunner,
    SubprocessRunner,
    build_minimal_env,
)

BASE_SHA = "a" * 40
OTHER_SHA = "b" * 40
PATCH = "diff --git a/app.py b/app.py\n--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n-x = 1\n+x = 2\n"
HEAD_BRANCH = "autofix/fix-deadbeef"


@pytest.fixture()
def db(tmp_path: Path) -> Any:
    engine = create_engine(f"sqlite:///{(tmp_path / 'unit-publish.db').as_posix()}", future=True)
    Base.metadata.create_all(engine)
    session: Session = sessionmaker(bind=engine, future=True)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def seed_run(
    db: Session,
    tmp_path: Path,
    *,
    attempt_status: str = "verified",
    work_branch: str | None = HEAD_BRANCH,
    base_sha: str = BASE_SHA,
    artifact_base_sha: str | None = None,
    with_patch_artifact: bool = True,
    changed_files: tuple[str, ...] = ("app.py",),
    checks: tuple[tuple[str, str], ...] = (("syntax", "passed"),),
    finding_status: str = "repaired",
    extra_finding: dict[str, Any] | None = None,
) -> SimpleNamespace:
    repo = Repository(
        provider="github",
        display_name="acme/demo",
        canonical_location=str(tmp_path / "work"),
        default_branch="main",
    )
    db.add(repo)
    db.flush()
    run = AnalysisRun(repository_id=repo.id, base_commit_sha=base_sha, status="succeeded", run_type="autofix")
    db.add(run)
    db.flush()
    finding = Finding(
        repository_id=repo.id,
        analysis_run_id=run.id,
        fingerprint="fp-primary",
        category="code_quality",
        rule_id="R1",
        title="Insecure default",
        severity="high",
        confidence="high",
        status=finding_status,
        source_scanner="ruff",
    )
    db.add(finding)
    db.flush()
    if extra_finding is not None:
        db.add(
            Finding(
                repository_id=repo.id,
                analysis_run_id=run.id,
                fingerprint="fp-extra",
                category=extra_finding.get("category", "security"),
                rule_id=extra_finding.get("rule_id", "R2"),
                title=extra_finding.get("title", "Second issue"),
                severity=extra_finding.get("severity", "critical"),
                confidence="high",
                status=extra_finding.get("status", "repaired"),
                source_scanner="bandit",
            )
        )
        db.flush()

    attempt = RepairAttempt(
        finding_id=finding.id,
        analysis_run_id=run.id,
        base_commit_sha=base_sha,
        work_branch=work_branch,
        status=attempt_status,
        result_summary="Verified repair for Insecure default",
    )
    db.add(attempt)
    db.flush()
    db.add(
        Patch(
            repair_attempt_id=attempt.id,
            diff=PATCH,
            changed_files=json.dumps(list(changed_files)),
            validation_status="applied_in_sandbox",
        )
    )
    if with_patch_artifact:
        artifact_file = tmp_path / "verified_patch.txt"
        artifact_file.write_text(PATCH, encoding="utf-8")
        artifact = Artifact(
            analysis_run_id=run.id,
            repair_attempt_id=attempt.id,
            artifact_type="verified_patch",
            path=str(artifact_file),
            checksum_sha256=compute_sha256(PATCH),
            size_bytes=len(PATCH.encode("utf-8")),
        )
        db.add(artifact)
        db.flush()
    else:
        artifact = None
    db.add(
        PatchArtifact(
            repair_attempt_id=attempt.id,
            content_hash=compute_sha256(PATCH),
            changed_files=json.dumps(list(changed_files)),
            diff_ref=artifact.id if artifact is not None else None,
            base_commit_sha=artifact_base_sha if artifact_base_sha is not None else base_sha,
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
    return SimpleNamespace(repo=repo, run=run, finding=finding, attempt=attempt)


def make_service(
    tmp_path: Path,
    db: Session,
    *,
    runner: RecordingCommandRunner | None = None,
    config: AutoFixConfig | None = None,
) -> tuple[GitHubService, RecordingCommandRunner]:
    recorder = runner if runner is not None else RecordingCommandRunner()
    service = GitHubService(
        config if config is not None else AutoFixConfig(),
        tmp_path / "data",
        runner=recorder,
        gh_command=["gh"],
        work_dir=tmp_path / "worktrees",
    )
    return service, recorder


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


def test_validate_head_branch_accepts_dedicated_autofix_branch() -> None:
    assert validate_head_branch("autofix/fix-1234abcd", "main") == "autofix/fix-1234abcd"


@pytest.mark.parametrize(
    "branch",
    ["main", "master", "feature/x", "autofix/../../main", "autofix/a b", "-autofix/x", "autofix/x.lock", ""],
)
def test_validate_head_branch_rejects_unsafe_names(branch: str) -> None:
    with pytest.raises(PolicyViolationError):
        validate_head_branch(branch, "main")


def test_validate_head_branch_rejects_default_branch() -> None:
    with pytest.raises(PolicyViolationError):
        validate_head_branch("main", "main")


def test_validate_base_sha_requires_exact_40_hex() -> None:
    assert validate_base_sha(BASE_SHA.upper()) == BASE_SHA
    for bad in ("", "abc", "z" * 40, BASE_SHA + "a"):
        with pytest.raises(VerificationFailureError):
            validate_base_sha(bad)


def _request(**overrides: Any) -> PublishRequest:
    defaults: dict[str, Any] = {
        "run_id": "11111111-2222-3333-4444-555555555555",
        "attempt_id": "99999999-8888-7777-6666-555555555555",
        "repo_path": Path("/tmp/does-not-matter"),
        "repository_slug": "acme/demo",
        "base_sha": BASE_SHA,
        "base_branch": "main",
        "head_branch": HEAD_BRANCH,
        "patch_diff": PATCH,
        "changed_files": ("app.py",),
        "finding_ids": ("f1",),
        "finding_titles": ("Insecure default",),
        "summary": "Verified repair for Insecure default",
        "draft": True,
        "checks": (
            VerificationRow(check_type="syntax", status="passed", command="python -m py_compile", exit_code=0),
            VerificationRow(check_type="origin_scanner_rescan", status="skipped"),
        ),
        "patch_checksum": "c" * 64,
    }
    defaults.update(overrides)
    return PublishRequest(**defaults)


def test_build_pr_title_is_bounded() -> None:
    title = build_pr_title(_request(finding_titles=("x" * 400,)))
    assert len(title) <= 120
    assert title.startswith("AutoFix OS: verified repair for ")


def test_pr_body_contains_every_required_section() -> None:
    body = build_pr_body(_request(), commit_sha="d" * 40)
    assert BASE_SHA in body
    assert "app.py" in body
    assert "### Verification matrix" in body
    assert "| syntax |" in body
    assert "### Checks not run" in body
    assert "regression_test" in body
    assert "origin_scanner_rescan (skipped)" in body
    assert "### Residual risk" in body
    assert "does not prove that the repository is bug-free" in body
    assert "Auto-merge: disabled. Auto-deploy: disabled." in body
    assert "d" * 40 in body


def test_pr_body_redacts_secrets_and_strips_ansi() -> None:
    secret = "ghp_" + "A" * 40
    body = build_pr_body(
        _request(
            finding_titles=(f"title \x1b[31m{secret}\x1b[0m",),
            summary=f"summary with {secret}",
            changed_files=(f"src/{secret}.py",),
        ),
        commit_sha="d" * 40,
    )
    assert secret not in body
    assert "\x1b" not in body
    assert "[REDACTED]" in body


def test_escape_markdown_inline_neutralises_html_and_backticks() -> None:
    assert escape_markdown_inline("<img src=x onerror=alert(1)>`code`") == (
        "&lt;img src=x onerror=alert(1)&gt;'code'"
    )


def test_checks_not_run_reports_missing_and_unevaluated() -> None:
    rows = (
        VerificationRow(check_type="syntax", status="passed"),
        VerificationRow(check_type="secrets_scan", status="inconclusive"),
    )
    names = checks_not_run(rows)
    assert "secrets_scan (inconclusive)" in names
    assert "regression_test" in names
    assert "syntax" not in names


def test_github_slug_parsing() -> None:
    assert github_slug_from_remote("https://github.com/acme/demo.git") == "acme/demo"
    assert github_slug_from_remote("git@github.com:acme/demo.git") == "acme/demo"
    assert github_slug_from_remote("ssh://git@github.com/acme/demo") == "acme/demo"
    assert github_slug_from_remote("file:///C:/tmp/origin.git") is None


def test_result_ref_round_trip() -> None:
    raw = encode_result_ref("https://github.com/acme/demo/pull/3", 3, "e" * 40)
    assert decode_result_ref(raw) == ("https://github.com/acme/demo/pull/3", 3, "e" * 40)
    assert decode_result_ref("not-json") == (None, None, None)


def test_build_minimal_env_drops_tokens_and_forces_non_interactive() -> None:
    env = build_minimal_env(
        {
            "PATH": "/usr/bin",
            "GH_TOKEN": "ghp_secret",
            "GITHUB_TOKEN": "ghp_secret",
            "AWS_SECRET_ACCESS_KEY": "secret",
            "SystemRoot": "C:\\Windows",
        }
    )
    assert env["PATH"] == "/usr/bin"
    assert env["SystemRoot"] == "C:\\Windows"
    assert "GH_TOKEN" not in env
    assert "GITHUB_TOKEN" not in env
    assert "AWS_SECRET_ACCESS_KEY" not in env
    assert env["GIT_TERMINAL_PROMPT"] == "0"
    assert env["GH_PROMPT_DISABLED"] == "1"


def test_fake_gh_on_path_is_discoverable_and_executable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bin_dir = tmp_path / "fake_bin"
    bin_dir.mkdir()
    (bin_dir / "fake_gh.py").write_text(
        "import sys\nif sys.argv[1:2] == ['--version']:\n    print('gh version 9.9.9 (fake)')\n"
        "else:\n    print('ok')\n",
        encoding="utf-8",
    )
    # The shim must be named "gh" and be executable on POSIX: the GitHub
    # runners ship a real gh, so a Windows-only ".cmd" shim is bypassed and
    # the real (unauthenticated) gh is invoked instead.
    if os.name == "nt":
        shim = bin_dir / "gh.cmd"
        shim.write_text('@echo off\r\npython "%~dp0fake_gh.py" %*\r\n', encoding="ascii")
    else:
        shim = bin_dir / "gh"
        shim.write_text(
            f"""#!/bin/sh
exec {shlex.quote(sys.executable)} {shlex.quote(str(bin_dir / "fake_gh.py"))} "$@"
""",
            encoding="utf-8",
        )
        shim.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")

    import shutil

    resolved = shutil.which("gh")
    assert resolved is not None
    assert Path(resolved).name.lower() == shim.name.lower()

    runner = SubprocessRunner()
    result = runner.run([resolved, "--version"], cwd=tmp_path, timeout=30)
    assert result.ok, result.stderr
    assert "9.9.9" in result.stdout

    service = GitHubService(AutoFixConfig(), tmp_path / "data")
    assert service._resolve_gh_command() == [resolved]


# ---------------------------------------------------------------------------
# Gate contract: a rejected publication starts no subprocess
# ---------------------------------------------------------------------------


def test_verified_repair_with_unverified_attempt_creates_no_subprocess(db: Session, tmp_path: Path) -> None:
    seeded = seed_run(db, tmp_path, attempt_status="rejected")
    service, recorder = make_service(tmp_path, db)
    with pytest.raises(VerificationFailureError):
        service.publish_pull_request(db, seeded.run.id)
    assert recorder.calls == []


def test_missing_patch_artifact_creates_no_subprocess(db: Session, tmp_path: Path) -> None:
    seeded = seed_run(db, tmp_path, with_patch_artifact=False)
    service, recorder = make_service(tmp_path, db)
    with pytest.raises(VerificationFailureError):
        service.publish_pull_request(db, seeded.run.id)
    assert recorder.calls == []


def test_stale_base_creates_no_subprocess(db: Session, tmp_path: Path) -> None:
    seeded = seed_run(db, tmp_path, artifact_base_sha=OTHER_SHA)
    service, recorder = make_service(tmp_path, db)
    with pytest.raises(VerificationFailureError):
        service.publish_pull_request(db, seeded.run.id)
    assert recorder.calls == []


def test_default_branch_destination_creates_no_subprocess(db: Session, tmp_path: Path) -> None:
    seeded = seed_run(db, tmp_path, work_branch="main")
    service, recorder = make_service(tmp_path, db)
    with pytest.raises(PolicyViolationError):
        service.publish_pull_request(db, seeded.run.id)
    assert recorder.calls == []


def test_non_autofix_branch_creates_no_subprocess(db: Session, tmp_path: Path) -> None:
    seeded = seed_run(db, tmp_path, work_branch="feature/my-fix")
    service, recorder = make_service(tmp_path, db)
    with pytest.raises(PolicyViolationError):
        service.publish_pull_request(db, seeded.run.id)
    assert recorder.calls == []


def test_disabled_github_creates_no_subprocess(db: Session, tmp_path: Path) -> None:
    seeded = seed_run(db, tmp_path)
    service, recorder = make_service(
        tmp_path, db, config=AutoFixConfig(github=GitHubConfig(enabled=False))
    )
    with pytest.raises(PolicyViolationError):
        service.publish_pull_request(db, seeded.run.id)
    assert recorder.calls == []


def test_disallowed_repository_creates_no_subprocess(db: Session, tmp_path: Path) -> None:
    seeded = seed_run(db, tmp_path)
    service, recorder = make_service(
        tmp_path, db, config=AutoFixConfig(github=GitHubConfig(allowed_repositories=["other/repo"]))
    )
    with pytest.raises(PolicyViolationError):
        service.publish_pull_request(db, seeded.run.id)
    assert recorder.calls == []


def test_unknown_run_creates_no_subprocess(db: Session, tmp_path: Path) -> None:
    service, recorder = make_service(tmp_path, db)
    with pytest.raises(AutoFixError):
        service.publish_pull_request(db, "no-such-run")
    assert recorder.calls == []


def test_changed_file_cap_creates_no_subprocess(db: Session, tmp_path: Path) -> None:
    seeded = seed_run(db, tmp_path, changed_files=tuple(f"src/f{i}.py" for i in range(12)))
    service, recorder = make_service(tmp_path, db)
    with pytest.raises(PolicyViolationError):
        service.publish_pull_request(db, seeded.run.id)
    assert recorder.calls == []


def test_high_severity_claimed_resolved_without_verified_attempt_is_rejected(
    db: Session, tmp_path: Path
) -> None:
    seeded = seed_run(db, tmp_path, extra_finding={"severity": "critical", "status": "repaired"})
    service, recorder = make_service(tmp_path, db)
    with pytest.raises(VerificationFailureError):
        service.publish_pull_request(db, seeded.run.id)
    assert recorder.calls == []


def test_durable_idempotency_key_short_circuits_before_any_subprocess(db: Session, tmp_path: Path) -> None:
    seeded = seed_run(db, tmp_path)
    service, recorder = make_service(tmp_path, db)

    key_source = f"{seeded.repo.id}|{BASE_SHA}|{HEAD_BRANCH}|main"
    db.add(
        IdempotencyKey(
            scope=PUBLISH_SCOPE,
            key=hashlib.sha256(key_source.encode()).hexdigest(),
            result_ref=encode_result_ref("https://github.com/acme/demo/pull/9", 9, "f" * 40),
        )
    )
    db.commit()

    payload = service.publish_pull_request(db, seeded.run.id)
    assert recorder.calls == []
    assert payload["status"] == "existing"
    assert payload["existing"] is True
    assert payload["pr_url"] == "https://github.com/acme/demo/pull/9"
    assert payload["base_sha"] == BASE_SHA
    assert "Verification matrix" in payload["body"]


def test_returned_payload_keeps_cli_contract_keys(db: Session, tmp_path: Path) -> None:
    seeded = seed_run(db, tmp_path)
    service, recorder = make_service(tmp_path, db)

    key_source = f"{seeded.repo.id}|{BASE_SHA}|{HEAD_BRANCH}|main"
    db.add(
        IdempotencyKey(
            scope=PUBLISH_SCOPE,
            key=hashlib.sha256(key_source.encode()).hexdigest(),
            result_ref=encode_result_ref(None, None, "f" * 40),
        )
    )
    db.commit()
    payload = service.publish_pull_request(db, seeded.run.id, draft=False)
    for key in ("status", "branch", "draft", "title", "body", "base_sha"):
        assert key in payload
    assert recorder.calls == []
