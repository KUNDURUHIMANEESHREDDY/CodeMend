"""Verified-branch publication: isolated materialization, non-force push, PR.

The *gates* live in :mod:`autofix_os.application.github_service` so that a
rejected publication performs zero subprocess side effects. Everything in this
module runs strictly after those gates pass, and is deliberately shaped so the
destructive operations are impossible to reach accidentally:

* the verified patch is materialized into a fresh clone created by AutoFix
  under its own work directory -- the user's active working tree is never
  checked out, cleaned, or written to;
* the clone's ``origin`` is repointed at the operator's remote, and a remote
  URL that resolves back to the local working repository is refused;
* the push refspec is built without a leading ``+``, ``--force`` is never
  passed, and only ``refs/heads/autofix/...`` can be pushed;
* a pull request is created with an explicit ``--head``/``--base``; merge and
  deploy do not exist as code paths here.

Every string that reaches a log line, an exception message, or the pull-request
body is redacted for secrets and stripped of ANSI/control characters first.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from autofix_os.config.redaction import redact_string
from autofix_os.domain.errors import (
    AuthenticationError,
    AutoFixError,
    OperationCancelledError,
    PolicyViolationError,
    VerificationFailureError,
)
from autofix_os.domain.exit_codes import ExitCode
from autofix_os.github.runner import CommandResult, CommandRunner
from autofix_os.patching.blob_restorer import BlobRestorer
from autofix_os.patching.diff_policy import DiffPolicy, DiffPolicyViolationError
from autofix_os.persistence.run_records import patch_digest
from autofix_os.repository.git_adapter import normalize_patch_diff
from autofix_os.telemetry.logging import sanitize_terminal_string

#: Only a dedicated repair branch may be pushed (spec section 11.2: never the
#: default/protected branch).
AUTOFIX_BRANCH_PREFIX = "autofix/"

#: The outcome status of a publication that was refused before anything was
#: pushed. The caller turns it into the project's refusal error: nothing was
#: committed, pushed, or opened.
PUBLISH_REFUSED = "refused"


class _PublicationRefused(Exception):
    """Internal signal: this publication is refused, nothing was pushed."""

#: Checks the repair/verification pipeline is expected to have considered. Any
#: name here that is absent from the persisted matrix is reported under
#: "Checks not run" in the pull-request body, so a reader is never shown an
#: implied pass for a check that never executed. Diff policy is deliberately
#: excluded: it is evaluated outside the verification-check table, and claiming
#: it "did not run" would itself be inaccurate.
EXPECTED_CHECKS: tuple[str, ...] = (
    "syntax",
    "origin_scanner_rescan",
    "secrets_scan",
    "regression_test",
    "unit_tests",
    "integration_build",
)

_DEFAULT_BRANCH_TIMEOUT = 30.0
_PROBE_TIMEOUT = 15.0
_CLONE_TIMEOUT = 300.0
_COMMIT_TIMEOUT = 60.0
_PUSH_TIMEOUT = 180.0
_GH_TIMEOUT = 120.0

_HEX40 = re.compile(r"^[0-9a-fA-F]{40}$")
_OWNER_REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_FORBIDDEN_BRANCH_CHARS = frozenset(' ~^:?*[\\')
_GITHUB_URL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^https?://(?:[^@/]+@)?github\.com/(?P<slug>[^/\s]+/[^/\s]+)$", re.IGNORECASE),
    re.compile(r"^(?:ssh://)?git@github\.com[:/](?P<slug>[^/\s]+/[^/\s]+)$", re.IGNORECASE),
)


def sanitize_pr_text(text: str) -> str:
    """Redact secrets then strip ANSI/control characters from *text*."""
    return sanitize_terminal_string(redact_string(text))


def escape_markdown_inline(value: str) -> str:
    """Make *value* safe to interpolate into a markdown body.

    Backticks are removed (they would otherwise let a finding title break out of
    a code span) and HTML-significant characters are entity-escaped, which
    neutralises raw-HTML injection in the rendered pull request.
    """
    cleaned = sanitize_pr_text(value).replace("`", "'")
    cleaned = cleaned.replace("\r", " ").replace("\n", " ").strip()
    return cleaned.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def safe_message(text: str, limit: int = 2000) -> str:
    """One-line, redacted, ANSI-free rendering of subprocess output for errors."""
    cleaned = sanitize_pr_text(text).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned[:limit]


def _short(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "\u2026"


def validate_head_branch(head_branch: str, base_branch: str) -> str:
    """Pure validation of the branch that may be pushed.

    Raises :class:`PolicyViolationError` (exit 3) before any subprocess runs.
    """
    branch = head_branch
    if not branch or branch != branch.strip():
        raise PolicyViolationError("Publication Gate Rejected: repair branch name is empty or has surrounding whitespace.")
    if base_branch and branch == base_branch:
        raise PolicyViolationError(
            f"Publication Gate Rejected: refusing to push to the default/protected branch '{base_branch}'."
        )
    if not branch.startswith(AUTOFIX_BRANCH_PREFIX):
        raise PolicyViolationError(
            f"Publication Gate Rejected: repair branch '{branch}' must be a dedicated "
            f"'{AUTOFIX_BRANCH_PREFIX}...' branch."
        )
    if (
        branch.startswith("-")
        or branch.endswith("/")
        or branch.endswith(".")
        or branch.endswith(".lock")
        or ".." in branch
        or "//" in branch
        or "@{" in branch
        or any(char in _FORBIDDEN_BRANCH_CHARS for char in branch)
    ):
        raise PolicyViolationError(f"Publication Gate Rejected: repair branch '{branch}' is not a valid Git branch name.")
    return branch


def validate_base_sha(base_sha: str) -> str:
    """Require an exact 40-character commit object id."""
    if not base_sha or not _HEX40.match(base_sha.strip()):
        raise VerificationFailureError(
            f"Publication Gate Rejected: base commit SHA '{base_sha}' is not an exact 40-character commit id; "
            "the repair base is stale or unknown."
        )
    return base_sha.strip().lower()


def validate_remote_url(remote_url: str) -> str:
    """Require a remote URL that git will read as a location, not an option.

    The URL comes out of the repository's own configuration, so it is
    attacker-influenced: a repository can name any remote it likes. A URL
    that starts with "-" is parsed by git as an option (``--upload-pack=...``
    would run a program), and a URL with a control character can split an
    argument. Both are refused before any subprocess runs.
    """
    candidate = remote_url.strip()
    if not candidate:
        raise PolicyViolationError(
            "Publication Gate Rejected: the configured remote has an empty URL."
        )
    if candidate.startswith("-"):
        raise PolicyViolationError(
            "Publication Gate Rejected: refusing a remote URL that starts with '-'; "
            "git would read it as an option, not as a location."
        )
    if any(ord(char) < 0x20 for char in candidate):
        raise PolicyViolationError(
            "Publication Gate Rejected: the configured remote URL contains a control "
            "character."
        )
    return candidate


@dataclass(frozen=True)
class VerificationRow:
    """One persisted verification check, as shown in the PR matrix."""

    check_type: str
    status: str
    required: bool = True
    command: str | None = None
    exit_code: int | None = None


@dataclass(frozen=True)
class PublishRequest:
    """Everything the publisher needs; assembled only after all gates pass."""

    run_id: str
    attempt_id: str
    repo_path: Path
    repository_slug: str
    base_sha: str
    base_branch: str
    head_branch: str
    patch_diff: str
    changed_files: tuple[str, ...]
    finding_ids: tuple[str, ...]
    finding_titles: tuple[str, ...]
    summary: str
    draft: bool
    checks: tuple[VerificationRow, ...]
    patch_checksum: str | None = None
    remote: str = "origin"


@dataclass(frozen=True)
class PullRequestRef:
    url: str | None
    number: int | None
    draft: bool = False


@dataclass(frozen=True)
class PublishOutcome:
    """Public result of ``publish_pull_request`` (superset of the old payload)."""

    status: str
    branch: str
    base_branch: str
    draft: bool
    title: str
    body: str
    base_sha: str
    commit_sha: str
    changed_files: tuple[str, ...]
    checks: tuple[VerificationRow, ...]
    checks_not_run: tuple[str, ...]
    pushed: bool
    existing: bool
    repository: str
    pr_url: str | None = None
    pr_number: int | None = None
    #: Why the publication was refused. ``None`` when it was not refused.
    refusal_reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "branch": self.branch,
            "base_branch": self.base_branch,
            "draft": self.draft,
            "title": self.title,
            "body": self.body,
            "base_sha": self.base_sha,
            "commit_sha": self.commit_sha,
            "changed_files": list(self.changed_files),
            "checks": [
                {
                    "check_type": row.check_type,
                    "status": row.status,
                    "required": row.required,
                    "command": row.command,
                    "exit_code": row.exit_code,
                }
                for row in self.checks
            ],
            "checks_not_run": list(self.checks_not_run),
            "pushed": self.pushed,
            "existing": self.existing,
            "repository": self.repository,
            "pr_url": self.pr_url,
            "pr_number": self.pr_number,
            "refusal_reason": self.refusal_reason,
        }


def checks_not_run(checks: Sequence[VerificationRow]) -> tuple[str, ...]:
    """Expected checks that never ran, plus recorded checks that did not execute."""
    evaluated = {row.check_type for row in checks if row.status in {"passed", "failed", "not_applicable"}}
    missing = [name for name in EXPECTED_CHECKS if name not in evaluated]
    not_executed = sorted(
        f"{row.check_type} ({row.status})" for row in checks if row.status in {"skipped", "inconclusive"}
    )
    return tuple(missing + not_executed)


def build_pr_title(request: PublishRequest) -> str:
    """Deterministic PR title (rebuilt identically for existing PRs)."""
    if request.finding_titles:
        subject = "; ".join(escape_markdown_inline(title) for title in request.finding_titles[:3])
        if len(request.finding_titles) > 3:
            subject += f"; +{len(request.finding_titles) - 3} more"
    else:
        subject = f"run {request.run_id[:8]}"
    return _short(f"CodeMend: verified repair for {subject}", 120)


def build_pr_body(request: PublishRequest, commit_sha: str) -> str:
    """Deterministic markdown body, including limits and residual risk."""
    lines: list[str] = []
    lines.append("## CodeMend verified repair")
    lines.append("")
    lines.append(escape_markdown_inline(request.summary) or "Automated verified repair.")
    lines.append("")
    lines.append("### Provenance")
    lines.append("")
    lines.append(f"- **Run ID:** `{escape_markdown_inline(request.run_id)}`")
    lines.append(f"- **Repair attempt:** `{escape_markdown_inline(request.attempt_id)}`")
    if request.finding_ids:
        findings = ", ".join(f"`{escape_markdown_inline(fid)}`" for fid in request.finding_ids)
        lines.append(f"- **Linked finding IDs:** {findings}")
    lines.append(f"- **Base branch:** `{escape_markdown_inline(request.base_branch)}` at `{request.base_sha}`")
    lines.append(f"- **Head branch:** `{escape_markdown_inline(request.head_branch)}`")
    lines.append(f"- **Patch commit:** `{escape_markdown_inline(commit_sha)}`")
    if request.patch_checksum:
        lines.append(f"- **Patch artifact SHA-256:** `{escape_markdown_inline(request.patch_checksum)}`")
    lines.append("")
    lines.append(f"### Changed files ({len(request.changed_files)})")
    lines.append("")
    if request.changed_files:
        for path in request.changed_files:
            lines.append(f"- `{escape_markdown_inline(path)}`")
    else:
        lines.append("- (none recorded)")
    lines.append("")
    lines.append("### Verification matrix")
    lines.append("")
    if request.checks:
        lines.append("| Check | Command / rule | Required | Status | Exit code |")
        lines.append("|---|---|---|---|---|")
        for row in request.checks:
            command = escape_markdown_inline(row.command) if row.command else "-"
            exit_code = "" if row.exit_code is None else str(row.exit_code)
            lines.append(
                f"| {escape_markdown_inline(row.check_type)} | {command} | "
                f"{'yes' if row.required else 'no'} | {escape_markdown_inline(row.status)} | {exit_code} |"
            )
    else:
        lines.append("_No verification checks were persisted for this repair attempt._")
    lines.append("")
    lines.append("### Checks not run")
    lines.append("")
    not_run = checks_not_run(request.checks)
    if not_run:
        for name in not_run:
            lines.append(f"- `{escape_markdown_inline(name)}`")
    else:
        lines.append("- None recorded as skipped or missing.")
    lines.append("")
    lines.append("### Residual risk")
    lines.append("")
    lines.append("- The repair was produced by an automated pipeline (deterministic or model-assisted depending on operator configuration), not by human review.")
    lines.append(f"- The patch is based on `{request.base_sha}`. If `{escape_markdown_inline(request.base_branch)}` advanced since then, this patch is stale and must be revalidated before merge.")
    lines.append("- Checks listed under \"Checks not run\" did not execute and are not evidence of correctness.")
    lines.append("- Publication performed no container isolation, no merge, and no deployment.")
    lines.append("")
    lines.append("### Publication limits")
    lines.append("")
    lines.append(f"- Draft pull request: {'yes' if request.draft else 'no'}")
    lines.append("- Auto-merge: disabled. Auto-deploy: disabled.")
    lines.append("- Sanitized run report reference: `autofix report " + escape_markdown_inline(request.run_id) + "` (local artifact, not uploaded).")
    lines.append("- **Passing checks does not prove that the repository is bug-free. Human review is required before merging.**")
    lines.append("")
    return "\n".join(lines)


def encode_result_ref(pr_url: str | None, pr_number: int | None, commit_sha: str) -> str:
    """Compact durable idempotency payload stored in ``IdempotencyKey.result_ref``."""
    payload = {
        "url": sanitize_pr_text(pr_url) if pr_url else None,
        "number": pr_number,
        "commit": commit_sha,
    }
    return json.dumps(payload, separators=(",", ":"))


def decode_result_ref(raw: str | None) -> tuple[str | None, int | None, str | None]:
    """Inverse of :func:`encode_result_ref`; degrades to ``(None, None, None)``."""
    if not raw:
        return (None, None, None)
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return (None, None, None)
    if not isinstance(data, dict):
        return (None, None, None)
    url = data.get("url")
    number = data.get("number")
    commit = data.get("commit")
    return (
        url if isinstance(url, str) else None,
        number if isinstance(number, int) else None,
        commit if isinstance(commit, str) else None,
    )


def existing_outcome(
    request: PublishRequest,
    *,
    pr_url: str | None,
    pr_number: int | None,
    commit_sha: str,
) -> PublishOutcome:
    """Rebuild the outcome for an already-published repair (no subprocess)."""
    return PublishOutcome(
        status="existing",
        branch=request.head_branch,
        base_branch=request.base_branch,
        draft=request.draft,
        title=build_pr_title(request),
        body=build_pr_body(request, commit_sha),
        base_sha=request.base_sha,
        commit_sha=commit_sha,
        changed_files=request.changed_files,
        checks=request.checks,
        checks_not_run=checks_not_run(request.checks),
        pushed=False,
        existing=True,
        repository=request.repository_slug,
        pr_url=pr_url,
        pr_number=pr_number,
    )


def _refused_outcome(request: PublishRequest, reason: str) -> PublishOutcome:
    """The outcome of a publication that was refused before anything was pushed.

    The refusal is a *result*, not a crash: the caller reports it (and turns
    it into the project's refusal error). Nothing was committed, pushed or
    opened, so the outcome says exactly that.
    """
    return PublishOutcome(
        status=PUBLISH_REFUSED,
        branch=request.head_branch,
        base_branch=request.base_branch,
        draft=request.draft,
        title=build_pr_title(request),
        body=build_pr_body(request, ""),
        base_sha=request.base_sha,
        commit_sha="",
        changed_files=request.changed_files,
        checks=request.checks,
        checks_not_run=checks_not_run(request.checks),
        pushed=False,
        existing=False,
        repository=request.repository_slug,
        pr_url=None,
        pr_number=None,
        refusal_reason=reason,
    )


def github_slug_from_remote(remote_url: str) -> str | None:
    """Extract ``OWNER/REPO`` from a github.com remote URL, else ``None``."""
    normalized = remote_url.strip().rstrip("/")
    for pattern in _GITHUB_URL_PATTERNS:
        match = pattern.match(normalized)
        if match is None:
            continue
        slug = match.group("slug")
        if slug.endswith(".git"):
            slug = slug[: -len(".git")]
        if _OWNER_REPO.match(slug):
            return slug
    return None


class GitHubPublisher:
    """Materialize a verified patch, push a dedicated branch, open one PR."""

    def __init__(
        self,
        runner: CommandRunner,
        *,
        gh_command: Sequence[str],
        work_dir: Path,
        remote: str = "origin",
        diff_policy: DiffPolicy | None = None,
    ) -> None:
        if not gh_command or not gh_command[0]:
            raise AutoFixError("GitHub CLI command is not configured", ExitCode.INVALID_ARGUMENTS_OR_CONFIG)
        self._runner = runner
        self._gh_command = [str(part) for part in gh_command]
        self._work_dir = work_dir
        self._remote = remote
        # The operator's policy when the caller has one, the always-protected
        # defaults otherwise. The check itself is never optional.
        self._diff_policy = diff_policy if diff_policy is not None else DiffPolicy()

    # -- command helpers ---------------------------------------------------

    def _git(self, args: Sequence[str], *, cwd: Path, timeout: float) -> CommandResult:
        return self._runner.run(["git", *args], cwd=cwd, timeout=timeout)

    def _gh(self, args: Sequence[str], *, cwd: Path, timeout: float = _GH_TIMEOUT) -> CommandResult:
        return self._runner.run([*self._gh_command, *args], cwd=cwd, timeout=timeout)

    # -- public entry point ------------------------------------------------

    def publish(self, request: PublishRequest) -> PublishOutcome:
        # Pure validation first: an invalid base/branch raises before any
        # subprocess is started.
        request = replace(
            request,
            base_sha=validate_base_sha(request.base_sha),
            head_branch=validate_head_branch(request.head_branch, request.base_branch),
        )

        # The recorded checksum is the attestation of the patch: it says "this
        # exact text was verified". It must be the digest of the diff that is
        # about to be applied, committed and pushed, or the checksum printed
        # in the pull-request body attests nothing at all.
        refusal = self._attestation_refusal(request)
        if refusal is not None:
            return _refused_outcome(request, refusal)

        work_dir = self._ensure_work_dir()
        push_url, slug = self._resolve_push_target(request)
        self._probe_gh()

        clone_dir = Path(tempfile.mkdtemp(prefix="autofix-publish-", dir=str(work_dir)))
        try:
            self._prepare_clone(clone_dir, request, push_url)
            self._revalidate_remote_base(clone_dir, request, push_url)
            commit_sha = self._materialize_patch(clone_dir, request)
            pushed = self._push_branch(clone_dir, request, commit_sha)
            existing_pr = self._find_existing_pr(clone_dir, request, slug)
            if existing_pr is not None:
                return self._build_outcome(
                    request, commit_sha=commit_sha, pushed=pushed, existing_pr=existing_pr, created=False
                )
            created_pr = self._create_pr(clone_dir, request, slug, commit_sha)
            return self._build_outcome(
                request, commit_sha=commit_sha, pushed=pushed, existing_pr=created_pr, created=True
            )
        except _PublicationRefused as exc:
            return _refused_outcome(request, str(exc))
        finally:
            shutil.rmtree(clone_dir, ignore_errors=True)

    # -- steps -------------------------------------------------------------

    def _ensure_work_dir(self) -> Path:
        self._work_dir.mkdir(parents=True, exist_ok=True)
        return self._work_dir

    def _resolve_push_target(self, request: PublishRequest) -> tuple[str, str | None]:
        result = self._git(["remote", "get-url", self._remote], cwd=request.repo_path, timeout=_PROBE_TIMEOUT)
        self._raise_for_tool_failure(result, action="git remote get-url", tool="git")
        if not result.ok:
            raise PolicyViolationError(
                f"Publication Gate Rejected: repository '{request.repo_path}' has no usable "
                f"'{self._remote}' remote ({safe_message(result.combined_output)})."
            )
        push_url = validate_remote_url(result.stdout.strip())
        if not push_url:
            raise PolicyViolationError(f"Publication Gate Rejected: remote '{self._remote}' has no URL configured.")
        if _same_location(push_url, request.repo_path):
            raise PolicyViolationError(
                "Publication Gate Rejected: the configured remote resolves to the local working repository; "
                "refusing to push into the source tree."
            )
        slug = github_slug_from_remote(push_url)
        if slug is None and _OWNER_REPO.match(request.repository_slug):
            slug = request.repository_slug
        return push_url, slug

    def _probe_gh(self) -> None:
        result = self._gh(["--version"], cwd=self._work_dir, timeout=_PROBE_TIMEOUT)
        self._raise_for_tool_failure(result, action="gh --version", tool="gh")
        if not result.ok:
            self._raise_for_gh_failure(result, "gh --version")

    def _prepare_clone(self, clone_dir: Path, request: PublishRequest, push_url: str) -> None:
        clone = self._git(
            ["clone", "--quiet", "--no-checkout", "--", str(request.repo_path), str(clone_dir)],
            cwd=clone_dir.parent,
            timeout=_CLONE_TIMEOUT,
        )
        self._raise_for_tool_failure(clone, action="git clone", tool="git")
        if not clone.ok:
            raise AutoFixError(
                f"Failed to create isolated publication clone: {safe_message(clone.combined_output)}",
                ExitCode.INTERNAL_ERROR,
            )
        verify = self._git(["cat-file", "-e", f"{request.base_sha}^{{commit}}"], cwd=clone_dir, timeout=_PROBE_TIMEOUT)
        if verify.timed_out:
            self._raise_for_tool_failure(verify, action="git cat-file", tool="git")
        if not verify.ok:
            raise VerificationFailureError(
                f"Publication Gate Rejected: base commit {request.base_sha} is not present in "
                f"{request.repo_path}; the base is stale and the patch must be revalidated."
            )
        set_url = self._git(["remote", "set-url", "--", self._remote, push_url], cwd=clone_dir, timeout=_PROBE_TIMEOUT)
        self._raise_for_tool_failure(set_url, action="git remote set-url", tool="git")
        if not set_url.ok:
            raise AutoFixError(
                f"Failed to point the isolated clone at the publication remote: {safe_message(set_url.combined_output)}",
                ExitCode.INTERNAL_ERROR,
            )

    def _revalidate_remote_base(
        self, clone_dir: Path, request: PublishRequest, push_url: str
    ) -> None:
        """Refuse to publish when the remote base moved since verification.

        The verification engine compares the recorded base with the *local*
        ``HEAD``. It cannot see that the remote base branch advanced in the
        meantime, and pushing a branch based on an old commit does not fail by
        itself. So the remote base is asked directly, and every unverifiable
        answer is a refusal (fail closed): a missing ref, a failed or timed-out
        ``git ls-remote``, and a different SHA are all "not publishable".
        """
        ref = f"refs/heads/{request.base_branch}"
        result = self._git(
            ["ls-remote", "--heads", "--", push_url, ref], cwd=clone_dir, timeout=_PROBE_TIMEOUT
        )
        if result.timed_out:
            self._raise_for_tool_failure(result, action="git ls-remote", tool="git")
        if not result.ok:
            self._raise_for_tool_failure(result, action="git ls-remote", tool="git")
            raise AuthenticationError(
                "Publication Gate Rejected: the remote base could not be revalidated "
                f"({safe_message(result.combined_output) or 'git ls-remote failed'}); "
                "a patch against an unverified base is not publishable.",
                ExitCode.AUTH_OR_PROVIDER_FAILURE,
            )
        remote_sha = None
        for line in result.stdout.splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[1] == ref:
                remote_sha = parts[0].strip().lower()
                break
        if not remote_sha:
            raise VerificationFailureError(
                f"Publication Gate Rejected: the remote has no '{request.base_branch}' "
                f"branch ({ref}); the base is unverifiable and the patch is stale."
            )
        if remote_sha != request.base_sha:
            raise VerificationFailureError(
                f"Publication Gate Rejected: remote base '{request.base_branch}' moved from "
                f"{request.base_sha} to {remote_sha} since verification; the patch is stale "
                "and must be revalidated against the refreshed base before publication."
            )

    def _attestation_refusal(self, request: PublishRequest) -> str | None:
        """The reason this publication must be refused, or ``None``.

        The checksum recorded with the verified repair is the attestation: it
        says "this exact patch text was verified". The publication has to
        compare it with the diff it is about to apply, commit and push, or the
        checksum printed in the pull-request body attests nothing.
        """
        recorded = (request.patch_checksum or "").strip().lower()
        if not recorded:
            return None
        digest = patch_digest(request.patch_diff)
        if digest == recorded:
            return None
        return (
            "Publication Gate Rejected: the recorded patch checksum "
            f"{recorded[:12]} is not the digest {digest[:12]} of the patch that "
            "would be applied, committed and pushed; refusing to publish an "
            "unattested patch."
        )

    def _check_diff_policy(self, clone_dir: Path, request: PublishRequest) -> None:
        """Re-run the diff policy on the diff that is about to be applied.

        The repair path evaluates the policy against the worktree the patch
        came from. The publication path evaluates it again, against the clone
        it is about to modify: the diff that reaches ``git apply`` is the one
        that ends up in the pushed branch, so a swapped artifact must not be
        able to carry a protected-path edit into it. ``worktree`` is required
        -- without it the path checks look at the wrong tree.
        """
        try:
            self._diff_policy.validate_patch(request.patch_diff, worktree=clone_dir)
        except DiffPolicyViolationError as exc:
            raise _PublicationRefused(
                f"Publication Gate Rejected: the patch violates the diff policy: {exc}"
            ) from exc

    def _materialize_patch(self, clone_dir: Path, request: PublishRequest) -> str:
        checkout = self._git(
            ["checkout", "--quiet", "-B", request.head_branch, request.base_sha], cwd=clone_dir, timeout=_COMMIT_TIMEOUT
        )
        self._raise_for_tool_failure(checkout, action="git checkout", tool="git")
        if not checkout.ok:
            raise VerificationFailureError(
                f"Publication Gate Rejected: could not create branch '{request.head_branch}' at "
                f"{request.base_sha} ({safe_message(checkout.combined_output)})."
            )

        # The patch was captured against LF blobs. On Windows git writes CRLF
        # working-tree files on checkout regardless of core.autocrlf/core.eol
        # (the -c override above is a no-op on this platform), so the LF patch's
        # context lines would not match. Restore only the files the patch
        # touches, verbatim from their recorded blobs: ``git cat-file -p`` is
        # plumbing and bypasses smudge, yielding the exact LF bytes the patch
        # expects. Binary files pass through byte-exact.
        blob_restorer = BlobRestorer(self._runner)
        restored = blob_restorer.restore(clone_dir, request.changed_files)
        for rel, data in restored.items():
            (clone_dir / rel).write_bytes(data)

        # The diff policy is re-evaluated here, against the clone that is
        # about to be modified, before anything is applied to it.
        self._check_diff_policy(clone_dir, request)

        patch_fd, patch_name = tempfile.mkstemp(
            prefix="autofix-publish-", suffix=".patch", dir=str(clone_dir.parent)
        )
        os.close(patch_fd)
        patch_file = Path(patch_name)
        try:
            patch_file.write_text(
                normalize_patch_diff(request.patch_diff), encoding="utf-8", newline="\n"
            )
            applied = self._git(["apply", "--whitespace=nowarn", "--", str(patch_file)], cwd=clone_dir, timeout=_COMMIT_TIMEOUT)
            self._raise_for_tool_failure(applied, action="git apply", tool="git")
            if not applied.ok:
                raise VerificationFailureError(
                    "Publication Gate Rejected: the verified patch no longer applies cleanly to the recorded base "
                    f"{request.base_sha} ({safe_message(applied.combined_output)})."
                )
        finally:
            patch_file.unlink(missing_ok=True)

        add = self._git(["add", "-A"], cwd=clone_dir, timeout=_COMMIT_TIMEOUT)
        self._raise_for_tool_failure(add, action="git add", tool="git")
        if not add.ok:
            raise AutoFixError(f"Failed to stage the verified patch: {safe_message(add.combined_output)}", ExitCode.INTERNAL_ERROR)

        message = (
            f"CodeMend: verified repair for run {request.run_id}\n\n"
            f"Base commit: {request.base_sha}\n"
            f"Repair attempt: {request.attempt_id}\n"
            "Generated by CodeMend from a verified patch artifact."
        )
        commit = self._git(
            [
                "-c",
                "user.name=CodeMend",
                "-c",
                "user.email=autofix@localhost",
                "commit",
                "--quiet",
                "--no-verify",
                "-m",
                message,
            ],
            cwd=clone_dir,
            timeout=_COMMIT_TIMEOUT,
        )
        self._raise_for_tool_failure(commit, action="git commit", tool="git")
        if not commit.ok:
            raise AutoFixError(
                f"Failed to commit the verified patch on '{request.head_branch}': {safe_message(commit.combined_output)}",
                ExitCode.INTERNAL_ERROR,
            )

        head = self._git(["rev-parse", "HEAD"], cwd=clone_dir, timeout=_PROBE_TIMEOUT)
        commit_sha = head.stdout.strip()
        if not head.ok or not _HEX40.match(commit_sha):
            raise AutoFixError(
                f"Could not determine the publication commit SHA: {safe_message(head.combined_output)}",
                ExitCode.INTERNAL_ERROR,
            )
        return commit_sha.lower()

    def _push_branch(self, clone_dir: Path, request: PublishRequest, commit_sha: str) -> bool:
        refspec = f"refs/heads/{request.head_branch}:refs/heads/{request.head_branch}"
        if refspec.startswith("+"):
            raise AutoFixError("Internal error: refusing to build a force-push refspec", ExitCode.INTERNAL_ERROR)

        remote_branch = self._git(
            ["ls-remote", "--heads", "--", self._remote, f"refs/heads/{request.head_branch}"],
            cwd=clone_dir,
            timeout=_PUSH_TIMEOUT,
        )
        self._raise_for_tool_failure(remote_branch, action="git ls-remote", tool="git")
        if not remote_branch.ok:
            self._raise_for_push_failure(remote_branch, request)
        first_line = next((line for line in remote_branch.stdout.splitlines() if line.strip()), "")
        remote_sha = first_line.split()[0].strip().lower() if first_line else ""
        if remote_sha == commit_sha:
            # The identical commit is already on the remote: nothing to push.
            return False
        if remote_sha:
            raise VerificationFailureError(
                f"Publication Gate Rejected: remote branch '{request.head_branch}' already exists at "
                f"{remote_sha} but the verified repair commits to {commit_sha}; refusing to overwrite it."
            )

        push = self._git(
            ["push", "--porcelain", "--", self._remote, refspec], cwd=clone_dir, timeout=_PUSH_TIMEOUT
        )
        self._raise_for_tool_failure(push, action="git push", tool="git")
        if not push.ok:
            self._raise_for_push_failure(push, request)
        return True

    def _find_existing_pr(
        self, clone_dir: Path, request: PublishRequest, slug: str | None
    ) -> PullRequestRef | None:
        args = [
            "pr",
            "list",
            "--head",
            request.head_branch,
            "--base",
            request.base_branch,
            "--state",
            "open",
            "--limit",
            "10",
            "--json",
            "url,number,isDraft,headRefName,baseRefName",
        ]
        if slug:
            args += ["--repo", slug]
        result = self._gh(args, cwd=clone_dir, timeout=_GH_TIMEOUT)
        self._raise_for_gh_failure(result, "gh pr list")
        if not result.ok:
            raise AutoFixError(f"gh pr list failed: {safe_message(result.combined_output)}", ExitCode.AUTH_OR_PROVIDER_FAILURE)
        try:
            data = json.loads(result.stdout.strip() or "[]")
        except json.JSONDecodeError:
            return None
        if not isinstance(data, list):
            return None
        for item in data:
            if not isinstance(item, dict):
                continue
            if item.get("headRefName") != request.head_branch or item.get("baseRefName") != request.base_branch:
                continue
            url = item.get("url")
            number = item.get("number")
            return PullRequestRef(
                url=sanitize_pr_text(url) if isinstance(url, str) and url else None,
                number=number if isinstance(number, int) else None,
                draft=bool(item.get("isDraft")),
            )
        return None

    def _create_pr(
        self, clone_dir: Path, request: PublishRequest, slug: str | None, commit_sha: str
    ) -> PullRequestRef:
        title = build_pr_title(request)
        body = build_pr_body(request, commit_sha)
        args = [
            "pr",
            "create",
            "--head",
            request.head_branch,
            "--base",
            request.base_branch,
            "--title",
            title,
            "--body",
            body,
        ]
        if request.draft:
            args.append("--draft")
        if slug:
            args += ["--repo", slug]
        result = self._gh(args, cwd=clone_dir, timeout=_GH_TIMEOUT)
        self._raise_for_tool_failure(result, action="gh pr create", tool="gh")
        if not result.ok:
            lowered = result.combined_output.lower()
            if "already exists" in lowered:
                existing = self._find_existing_pr(clone_dir, request, slug)
                if existing is not None:
                    return existing
                raise VerificationFailureError(
                    f"A pull request for head '{request.head_branch}' based on '{request.base_branch}' already exists "
                    "but could not be loaded; refusing to create a duplicate."
                )
            self._raise_for_gh_failure(result, "gh pr create")
            raise AutoFixError(
                f"gh pr create failed: {safe_message(result.combined_output)}",
                ExitCode.AUTH_OR_PROVIDER_FAILURE,
            )
        url = _first_url(result.stdout)
        number = int(match.group(1)) if url and (match := re.search(r"/pull/(\d+)", url)) else None
        return PullRequestRef(url=url, number=number, draft=request.draft)

    def _build_outcome(
        self,
        request: PublishRequest,
        *,
        commit_sha: str,
        pushed: bool,
        existing_pr: PullRequestRef,
        created: bool,
    ) -> PublishOutcome:
        return PublishOutcome(
            status="published" if created else "existing",
            branch=request.head_branch,
            base_branch=request.base_branch,
            draft=existing_pr.draft if not created else request.draft,
            title=build_pr_title(request),
            body=build_pr_body(request, commit_sha),
            base_sha=request.base_sha,
            commit_sha=commit_sha,
            changed_files=request.changed_files,
            checks=request.checks,
            checks_not_run=checks_not_run(request.checks),
            pushed=pushed,
            existing=not created,
            repository=request.repository_slug,
            pr_url=existing_pr.url,
            pr_number=existing_pr.number,
        )

    # -- failure classification -------------------------------------------

    def _raise_for_tool_failure(self, result: CommandResult, *, action: str, tool: str) -> None:
        """Map timeout / missing-executable into the standard AutoFix errors."""
        if result.timed_out:
            raise OperationCancelledError(
                f"{action} timed out", ExitCode.CANCELLED_OR_DEADLINE_EXCEEDED
            )
        if result.returncode == 127:
            if tool == "gh":
                raise AuthenticationError(
                    "GitHub CLI (gh) not found on PATH. Install from https://cli.github.com/ and run 'gh auth login'.",
                    ExitCode.AUTH_OR_PROVIDER_FAILURE,
                )
            raise AuthenticationError(
                f"{tool} executable not found on PATH", ExitCode.AUTH_OR_PROVIDER_FAILURE
            )

    def _raise_for_push_failure(self, result: CommandResult, request: PublishRequest) -> None:
        text = result.combined_output
        lowered = text.lower()
        if result.timed_out:
            raise OperationCancelledError(
                f"git push timed out for branch '{request.head_branch}'", ExitCode.CANCELLED_OR_DEADLINE_EXCEEDED
            )
        if result.returncode == 127:
            raise AuthenticationError("git executable not found on PATH", ExitCode.AUTH_OR_PROVIDER_FAILURE)
        if any(token in lowered for token in ("non-fast-forward", "rejected", "already exists", "fetch first", "stale info")):
            raise VerificationFailureError(
                f"Publication Gate Rejected: push to '{request.head_branch}' was rejected; the remote branch has "
                f"diverged and the repair base is stale ({safe_message(text)})."
            )
        if any(token in lowered for token in ("rate limit", "429", "abuse detection")):
            raise AuthenticationError(
                f"git push failed: provider rate limit ({safe_message(text)})", ExitCode.AUTH_OR_PROVIDER_FAILURE
            )
        if any(
            token in lowered
            for token in (
                "authentication",
                "permission denied",
                "could not read username",
                "terminal prompts disabled",
                "bad credentials",
                "http 401",
                "http 403",
                "403",
                "401",
                "repository not found",
                "does not appear to be a git repository",
                "could not read from remote repository",
            )
        ):
            raise AuthenticationError(
                f"git push failed: authentication, authorization, or unreachable-remote error "
                f"({safe_message(text)}). Run 'gh auth login' / configure a Git credential helper; "
                "AutoFix never handles tokens.",
                ExitCode.AUTH_OR_PROVIDER_FAILURE,
            )
        raise AutoFixError(
            f"git push failed: {safe_message(text)}", ExitCode.AUTH_OR_PROVIDER_FAILURE
        )

    def _raise_for_gh_failure(self, result: CommandResult, action: str) -> None:
        if result.timed_out:
            raise OperationCancelledError(f"{action} timed out", ExitCode.CANCELLED_OR_DEADLINE_EXCEEDED)
        text = result.combined_output
        lowered = text.lower()
        if result.returncode == 127 or "executable not found" in lowered:
            raise AuthenticationError(
                "GitHub CLI (gh) not found on PATH. Install from https://cli.github.com/ and run 'gh auth login'.",
                ExitCode.AUTH_OR_PROVIDER_FAILURE,
            )
        if not result.ok:
            if any(token in lowered for token in ("rate limit", "secondary rate", "429", "abuse detection")):
                raise AuthenticationError(
                    f"{action} failed: GitHub API rate limit ({safe_message(text)})",
                    ExitCode.AUTH_OR_PROVIDER_FAILURE,
                )
            if any(
                token in lowered
                for token in (
                    "authentication",
                    "not logged",
                    "gh auth login",
                    "http 401",
                    "http 403",
                    "bad credentials",
                    "forbidden",
                    "permission denied",
                    "resource not accessible",
                )
            ):
                raise AuthenticationError(
                    f"{action} failed: authentication or authorization error ({safe_message(text)}). "
                    "Run 'gh auth login' with repository scope.",
                    ExitCode.AUTH_OR_PROVIDER_FAILURE,
                )


def _first_url(stdout: str) -> str | None:
    for line in stdout.splitlines():
        candidate = line.strip()
        if candidate.startswith("https://") or candidate.startswith("http://"):
            return sanitize_pr_text(candidate)
    return None


def _same_location(remote_url: str, repo_path: Path) -> bool:
    candidate = remote_url.strip()
    if candidate.lower().startswith("file://"):
        candidate = candidate[len("file://") :]
    # Windows file URLs look like file:///C:/path -> /C:/path.
    if len(candidate) > 2 and candidate[0] == "/" and candidate[2] == ":":
        candidate = candidate[1:]
    if not candidate:
        return False
    try:
        return Path(candidate).resolve() == repo_path.resolve()
    except (OSError, ValueError):
        return False
