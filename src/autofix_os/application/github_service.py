"""GitHub application service: terminal workflow using GitHub CLI (gh).

``publish_pull_request`` is a real publication path as of this revision. It:

1. runs every section-11.2 gate as a *pure* check (no subprocess at all), so a
   rejected publication cannot have produced a side effect;
2. checks durable :class:`IdempotencyKey` state, so a retried request returns
   the existing pull request instead of creating a second one;
3. materializes the verified patch in a fresh clone owned by CodeMend --
   never the user's active worktree;
4. pushes only a dedicated ``autofix/...`` branch to the configured remote,
   never with force;
5. creates a draft (by default) pull request via ``gh pr create`` with an
   explicit ``--head``/``--base`` and a body carrying the base SHA, changed
   files, verification matrix, checks not run, and residual risk.

Auth is entirely the ``gh`` CLI's business: tokens are never read, copied into
a child environment, logged, or returned. All output surfaced to a caller is
redacted and stripped of ANSI/control characters.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from autofix_os.application.query_service import QueryService
from autofix_os.config.redaction import redact_string
from autofix_os.config.schema import AutoFixConfig
from autofix_os.db.models import (
    Artifact,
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
    AutoFixError,
    PolicyViolationError,
    VerificationFailureError,
)
from autofix_os.domain.exit_codes import ExitCode
from autofix_os.github.api import GhApiClient
from autofix_os.github.publish import (
    AUTOFIX_BRANCH_PREFIX,
    PUBLISH_REFUSED,
    GitHubPublisher,
    PublishOutcome,
    PublishRequest,
    VerificationRow,
    decode_result_ref,
    encode_result_ref,
    existing_outcome,
    validate_base_sha,
    validate_head_branch,
)
from autofix_os.github.runner import CommandRunner, SubprocessRunner
from autofix_os.patching.diff_policy import DiffPolicy
from autofix_os.persistence.run_records import patch_digest
from autofix_os.security.redaction import safe_subprocess_message
from autofix_os.telemetry.logging import sanitize_terminal_string

#: Durable idempotency scope for pull-request publication.
PUBLISH_SCOPE = "github_publish"


@dataclass
class GitHubAuthStatus:
    is_authenticated: bool
    account: str | None
    protocol: str | None
    scopes: list[str]
    raw_message: str


class GitHubService:
    def __init__(
        self,
        config: AutoFixConfig,
        data_dir: Path,
        *,
        runner: CommandRunner | None = None,
        gh_command: Sequence[str] | None = None,
        work_dir: Path | None = None,
        remote: str = "origin",
    ) -> None:
        self.config = config
        self.github_cache_dir = data_dir / "github_cache"
        self.github_cache_dir.mkdir(parents=True, exist_ok=True)
        self.query_service = QueryService()
        self._runner = runner
        self._gh_command = list(gh_command) if gh_command is not None else None
        self._work_dir = work_dir if work_dir is not None else data_dir / "worktrees"
        self._remote = remote

    # -- read-only helpers (unchanged behaviour) ---------------------------

    def get_auth_status(self) -> GitHubAuthStatus:
        """Report what the ``gh`` CLI is authenticated as.

        The call goes through the command seam, so a test can answer it
        without a ``gh`` binary and without touching the credential store.
        The raw output is redacted and stripped of ANSI escapes before it is
        returned: the token itself is never part of ``gh auth status``, and
        nothing here may leak one.
        """
        gh_command = self._resolve_gh_command()
        result = self._resolve_runner().run([*gh_command, "auth", "status"], timeout=10.0)
        output = result.stdout + result.stderr
        is_auth = result.ok
        account = None
        protocol = None
        scopes: list[str] = []

        for line in output.splitlines():
            line_str = line.strip()
            if "Logged in to" in line_str and "account" in line_str:
                account = line_str.split("account")[-1].strip().split()[0]
            elif "Git operations protocol:" in line_str:
                protocol = line_str.split(":", 1)[-1].strip()
            elif "Token scopes:" in line_str:
                # Split on the first colon only: a scope such as
                # ``read:org`` carries one of its own.
                raw_scopes = line_str.split(":", 1)[-1].strip().replace("'", "").split(",")
                scopes = [s.strip() for s in raw_scopes if s.strip()]

        return GitHubAuthStatus(
            is_authenticated=is_auth,
            account=account,
            protocol=protocol,
            scopes=scopes,
            raw_message=sanitize_terminal_string(redact_string(output)),
        )

    def list_repositories(self, limit: int = 30) -> list[str]:
        gh_bin = shutil.which("gh")
        if not gh_bin:
            raise AuthenticationError("GitHub CLI (gh) not installed", ExitCode.AUTH_OR_PROVIDER_FAILURE)

        result = self._resolve_runner().run(
            [gh_bin, "repo", "list", "--limit", str(limit), "--json", "nameWithOwner"],
            timeout=15.0,
        )
        if not result.ok:
            raise AuthenticationError(
                f"Failed to list GitHub repositories: {safe_subprocess_message(result.stderr)}",
                ExitCode.AUTH_OR_PROVIDER_FAILURE,
            )

        try:
            data = json.loads(result.stdout)
            return [item["nameWithOwner"] for item in data if "nameWithOwner" in item]
        except Exception:
            return []

    def clone_or_fetch(self, owner_repo: str, ref: str | None = None) -> Path:
        gh_bin = shutil.which("gh")
        if not gh_bin:
            raise AuthenticationError("GitHub CLI (gh) not installed", ExitCode.AUTH_OR_PROVIDER_FAILURE)

        target_dir = self.github_cache_dir / owner_repo.replace("/", "_")
        runner = self._resolve_runner()
        if target_dir.exists():
            runner.run(["git", "fetch", "origin"], cwd=target_dir, timeout=60.0)
            if ref:
                runner.run(["git", "checkout", ref], cwd=target_dir, timeout=30.0)
        else:
            cmd = [gh_bin, "repo", "clone", owner_repo, str(target_dir), "--", "--depth=50"]
            if ref:
                cmd.extend(["--branch", ref])
            result = runner.run(cmd, timeout=120.0)
            if not result.ok:
                raise AutoFixError(
                    f"Failed to clone GitHub repository {owner_repo}: {safe_subprocess_message(result.stderr)}",
                    ExitCode.AUTH_OR_PROVIDER_FAILURE,
                )

        return target_dir

    # -- publication --------------------------------------------------------

    def publish_pull_request(
        self,
        db: Session,
        run_id: str,
        draft: bool = True,
    ) -> dict[str, Any]:
        """Publish a verified repair branch and open exactly one pull request.

        Every gate below runs before any subprocess is created, so a rejected
        publication has no side effects at all. The returned mapping is a
        superset of the previous ``{status, branch, draft, title, body,
        base_sha}`` payload.
        """
        run = self.query_service.get_run(db, run_id)
        repo = db.query(Repository).filter(Repository.id == run.repository_id).first()
        if repo is None:
            raise PolicyViolationError(
                "Publication Gate Rejected: no repository record is linked to this run."
            )

        attempt = (
            db.query(RepairAttempt)
            .filter(RepairAttempt.analysis_run_id == run_id)
            .order_by(RepairAttempt.started_at.desc())
            .first()
        )
        if attempt is None or attempt.status != "verified":
            state = attempt.status if attempt is not None else "no_repair"
            raise VerificationFailureError(
                f"Publication Gate Rejected: run {run_id} status is '{state}'. "
                "Only verified repairs may be published to GitHub."
            )

        patch_art = (
            db.query(PatchArtifact)
            .filter(PatchArtifact.repair_attempt_id == attempt.id)
            .order_by(PatchArtifact.created_at.desc())
            .first()
        )
        if patch_art is None or not patch_art.diff_ref:
            raise VerificationFailureError("Publication Gate Rejected: missing verified patch artifact.")
        if patch_art.status not in (None, "verified"):
            raise VerificationFailureError(
                f"Publication Gate Rejected: patch artifact status is '{patch_art.status}', not 'verified'."
            )

        base_sha = validate_base_sha(run.base_commit_sha or "")
        if patch_art.base_commit_sha and patch_art.base_commit_sha != base_sha:
            raise VerificationFailureError(
                f"Publication Gate Rejected: the verified patch targets base {patch_art.base_commit_sha} but the run "
                f"base is {base_sha}; the repair base is stale."
            )
        if attempt.base_commit_sha and attempt.base_commit_sha.lower() != base_sha:
            raise VerificationFailureError(
                f"Publication Gate Rejected: the repair attempt targets base {attempt.base_commit_sha} but the run "
                f"base is {base_sha}; the repair base is stale."
            )

        self._gate_publication_authorized(repo)

        patch_diff = self._load_patch_diff(db, attempt, patch_art)
        if not patch_diff.strip():
            raise VerificationFailureError(
                "Publication Gate Rejected: the verified patch artifact has no readable diff content."
            )

        changed_files = tuple(self._load_changed_files(db, patch_art, attempt))
        max_files = self.config.resources.max_changed_files_per_repair
        if max_files and len(changed_files) > max_files:
            raise PolicyViolationError(
                f"Publication Gate Rejected: the patch changes {len(changed_files)} files, "
                f"exceeding resources.max_changed_files_per_repair={max_files}."
            )

        default_branch = (repo.default_branch or "main").strip()
        head_branch = validate_head_branch(attempt.work_branch or f"autofix/fix-{run_id[:8]}", default_branch)
        self._gate_no_false_resolution(db, run_id)

        checks = self._load_verification_rows(db, attempt)
        finding_ids, finding_titles = self._load_linked_findings(db, attempt, run_id)
        summary = attempt.result_summary or (
            f"Verified repair for {'; '.join(finding_titles)}" if finding_titles else f"Verified repair for run {run_id}"
        )

        request = PublishRequest(
            run_id=run_id,
            attempt_id=attempt.id,
            repo_path=Path(repo.canonical_location),
            repository_slug=repo.display_name,
            base_sha=base_sha,
            base_branch=default_branch,
            head_branch=head_branch,
            patch_diff=patch_diff,
            changed_files=changed_files,
            finding_ids=finding_ids,
            finding_titles=finding_titles,
            summary=summary,
            draft=bool(draft or self.config.github.default_draft_pr),
            checks=checks,
            patch_checksum=patch_art.content_hash,
            remote=self._remote,
        )

        # Durable idempotency: a retried publication returns the recorded PR
        # without touching git or gh at all.
        idem_key = self._idempotency_key(repo, request)
        existing = (
            db.query(IdempotencyKey)
            .filter(IdempotencyKey.scope == PUBLISH_SCOPE, IdempotencyKey.key == idem_key)
            .first()
        )
        if existing is not None and existing.result_ref:
            url, number, commit_sha = decode_result_ref(existing.result_ref)
            outcome = existing_outcome(
                request, pr_url=url, pr_number=number, commit_sha=commit_sha or ""
            )
            return outcome.to_dict()

        publisher = GitHubPublisher(
            self._resolve_runner(),
            gh_command=self._resolve_gh_command(),
            work_dir=self._work_dir,
            remote=self._remote,
            diff_policy=DiffPolicy.from_config(self.config),
        )
        outcome = publisher.publish(request)

        if outcome.status == PUBLISH_REFUSED:
            # The publisher refused the patch itself (an unattested diff, or a
            # diff that violates the diff policy). Nothing was committed,
            # pushed or opened, and a refusal must not be recorded as a
            # durable publication: it is the project's refusal error.
            raise PolicyViolationError(
                outcome.refusal_reason or "Publication Gate Rejected: the publication was refused."
            )

        result_ref = encode_result_ref(outcome.pr_url, outcome.pr_number, outcome.commit_sha)
        if existing is None:
            db.add(
                IdempotencyKey(scope=PUBLISH_SCOPE, key=idem_key, result_ref=result_ref)
            )
        else:
            existing.result_ref = result_ref
        db.commit()

        self._record_publication_event(db, repo, run_id, attempt.id, outcome)
        return outcome.to_dict()

    # -- gates (pure: no subprocess, no filesystem writes) -----------------

    def _gate_publication_authorized(self, repo: Repository) -> None:
        if not self.config.github.enabled:
            raise PolicyViolationError(
                "Publication Gate Rejected: GitHub publication is disabled (github.enabled = false)."
            )
        if not self.config.github.use_gh_cli:
            raise AutoFixError(
                "Only publication through the authenticated 'gh' CLI is implemented; set github.use_gh_cli = true.",
                ExitCode.INVALID_ARGUMENTS_OR_CONFIG,
            )
        allowed = [entry.strip() for entry in self.config.github.allowed_repositories if entry.strip()]
        slug = (repo.display_name or "").strip()
        if allowed and slug.lower() not in {entry.lower() for entry in allowed}:
            raise PolicyViolationError(
                f"Publication Gate Rejected: repository '{slug}' is not in github.allowed_repositories."
            )

    def _gate_no_false_resolution(self, db: Session, run_id: str) -> None:
        """Never let a critical/high finding be represented as resolved without a verified attempt."""
        claimed = (
            db.query(Finding)
            .filter(
                Finding.analysis_run_id == run_id,
                Finding.severity.in_(("critical", "high")),
                Finding.status.in_(("repaired", "resolved", "resolved-verified", "resolved_verified")),
            )
            .all()
        )
        for finding in claimed:
            verified = (
                db.query(RepairAttempt)
                .filter(RepairAttempt.finding_id == finding.id, RepairAttempt.status == "verified")
                .first()
            )
            if verified is None:
                raise VerificationFailureError(
                    f"Publication Gate Rejected: finding {finding.id} is marked '{finding.status}' with no "
                    "verified repair attempt; refusing to represent it as resolved."
                )

    # -- data assembly ------------------------------------------------------

    def _load_patch_diff(self, db: Session, attempt: RepairAttempt, patch_art: PatchArtifact) -> str:
        artifact = db.query(Artifact).filter(Artifact.id == patch_art.diff_ref).first()
        if artifact is not None:
            try:
                text = Path(artifact.path).read_text(encoding="utf-8")
            except OSError:
                text = ""
            if text.strip():
                self._attest_patch(text, patch_art, artifact)
                return text
        patch = (
            db.query(Patch)
            .filter(Patch.repair_attempt_id == attempt.id)
            .order_by(Patch.created_at.desc())
            .first()
        )
        diff = (patch.diff or "") if patch is not None else ""
        if diff.strip():
            self._attest_patch(diff, patch_art, None)
        return diff

    def _attest_patch(
        self, diff_text: str, patch_art: PatchArtifact, artifact: Artifact | None
    ) -> None:
        """Refuse a patch whose bytes are not the ones that were verified.

        The local apply path compares the digest of the exact patch text with
        the digest recorded in the approval and refuses when the two differ.
        The publication path has to do the same: the checksum printed in the
        pull-request body is an attestation only if the diff that is committed
        and pushed is the diff that was verified.
        """
        digest = patch_digest(diff_text)
        recorded: list[tuple[str | None, str]] = [
            (patch_art.content_hash, "patch artifact content hash")
        ]
        if artifact is not None:
            recorded.append((artifact.checksum_sha256, "patch artifact checksum"))
        for value, label in recorded:
            if not value:
                continue
            if digest != value.strip().lower():
                raise PolicyViolationError(
                    "Publication Gate Rejected: the patch that would be published does not match "
                    f"the {label} recorded with the verified repair ({value[:12]} != {digest[:12]}); "
                    "refusing to publish an unattested patch."
                )

    def _load_changed_files(
        self, db: Session, patch_art: PatchArtifact, attempt: RepairAttempt
    ) -> list[str]:
        raw = patch_art.changed_files
        if not raw:
            patch = (
                db.query(Patch)
                .filter(Patch.repair_attempt_id == attempt.id)
                .order_by(Patch.created_at.desc())
                .first()
            )
            raw = patch.changed_files if patch is not None else None
        if not raw:
            return []
        try:
            parsed = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            parsed = None
        if isinstance(parsed, list):
            return [str(item) for item in parsed if str(item).strip()]
        return [line.strip() for line in str(raw).splitlines() if line.strip()]

    def _load_verification_rows(self, db: Session, attempt: RepairAttempt) -> tuple[VerificationRow, ...]:
        rows = (
            db.query(VerificationCheck)
            .filter(VerificationCheck.repair_attempt_id == attempt.id)
            .order_by(VerificationCheck.created_at.asc(), VerificationCheck.check_type.asc())
            .all()
        )
        return tuple(
            VerificationRow(
                check_type=row.check_type,
                status=row.status,
                required=True,
                command=row.command_or_rule,
                exit_code=row.exit_code,
            )
            for row in rows
        )

    def _load_linked_findings(
        self, db: Session, attempt: RepairAttempt, run_id: str
    ) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """Finding ids/titles this publication speaks for (attempt finding + repaired peers)."""
        ids: list[str] = []
        titles: list[str] = []
        candidates = [attempt.finding] if attempt.finding is not None else []
        candidates.extend(
            db.query(Finding)
            .filter(Finding.analysis_run_id == run_id, Finding.status.in_(("repaired", "resolved-verified")))
            .all()
        )
        for finding in candidates:
            if finding is None or finding.id in ids:
                continue
            ids.append(finding.id)
            titles.append(finding.title)
        return tuple(ids), tuple(titles)

    # -- idempotency and audit ---------------------------------------------

    def _idempotency_key(self, repo: Repository, request: PublishRequest) -> str:
        raw = f"{repo.id}|{request.base_sha}|{request.head_branch}|{request.base_branch}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _record_publication_event(
        self,
        db: Session,
        repo: Repository,
        run_id: str,
        attempt_id: str,
        outcome: PublishOutcome,
    ) -> None:
        from autofix_os.audit.audit import record_event

        record_event(
            db,
            repository_id=repo.id,
            analysis_run_id=run_id,
            repair_attempt_id=attempt_id,
            event_type="github_publication",
            actor="autofix_cli",
            details={
                "status": outcome.status,
                "branch": outcome.branch,
                "base_branch": outcome.base_branch,
                "base_sha": outcome.base_sha,
                "commit_sha": outcome.commit_sha,
                "pushed": outcome.pushed,
                "pr_url": outcome.pr_url,
                "pr_number": outcome.pr_number,
                "draft": outcome.draft,
            },
        )
        db.commit()

    # -- GitHub REST API ------------------------------------------------------

    def api_client(self) -> GhApiClient:
        """The REST API client, on the same command seam as publication."""
        return GhApiClient(self._resolve_runner(), gh_command=self._resolve_gh_command())

    def create_pull_request(
        self,
        owner: str,
        repo: str,
        *,
        title: str,
        body: str,
        head: str,
        base: str,
        draft: bool = False,
    ) -> dict[str, Any]:
        """Open a pull request through the GitHub REST API.

        Every API failure keeps its own type (not found, forbidden, rate
        limit, invalid payload, server error), so the caller can say what to
        do about it. See :mod:`autofix_os.github.api`.
        """
        response = self.api_client().create_pull_request(
            owner,
            repo,
            title=title,
            body=body,
            head=head,
            base=base,
            draft=draft,
        )
        return response.body

    # -- injection helpers --------------------------------------------------

    def _resolve_runner(self) -> CommandRunner:
        if self._runner is not None:
            return self._runner
        return SubprocessRunner()

    def _resolve_gh_command(self) -> list[str]:
        if self._gh_command is not None:
            if not self._gh_command or not self._gh_command[0]:
                raise AuthenticationError("GitHub CLI command is not configured", ExitCode.AUTH_OR_PROVIDER_FAILURE)
            return list(self._gh_command)
        gh_bin = shutil.which("gh")
        if not gh_bin:
            raise AuthenticationError(
                "GitHub CLI (gh) not found in PATH. Install from https://cli.github.com/ and run 'gh auth login'.",
                ExitCode.AUTH_OR_PROVIDER_FAILURE,
            )
        return [gh_bin]


__all__ = ["AUTOFIX_BRANCH_PREFIX", "GitHubAuthStatus", "GitHubService", "PUBLISH_SCOPE"]
