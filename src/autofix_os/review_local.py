"""Local, network-free review of a repository's pending changes.

Pre-commit / pre-push counterpart to the GitHub PR review in
``github/pr_review.py``: same heuristic changed-line checks, same finding
shape, same walkthrough rendering — but sourced from a local ``git diff``
instead of the GitHub API. Nothing is posted anywhere; the caller decides
what to do with the report.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from autofix_os.github.pr_review import (
    ReviewFinding,
    ReviewReport,
    build_walkthrough,
    inspect_patch,
)
from autofix_os.repository.git_adapter import GitError, assert_safe_git_config

_MAX_DIFF_BYTES = 4 * 1024 * 1024
_GIT_TIMEOUT_SECONDS = 60
_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
_DIFF_SPLIT = re.compile(r"(?m)^(?=diff --git )")


class LocalReviewError(ValueError):
    """The local repository or diff could not be reviewed."""


@dataclass(frozen=True)
class LocalFileStats:
    filename: str
    additions: int
    deletions: int

    @property
    def changes(self) -> int:
        return self.additions + self.deletions


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), "-c", "core.quotePath=false", *args],
        capture_output=True,
        timeout=_GIT_TIMEOUT_SECONDS,
        check=False,
    )
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise LocalReviewError(f"git {' '.join(args)} failed: {detail or 'unknown error'}")
    return result.stdout.decode("utf-8", errors="replace")


def _resolve_repo(path: Path) -> Path:
    path = path.expanduser().resolve()
    if not path.is_dir():
        raise LocalReviewError(f"not a directory: {path}")
    inside = _git(path, "rev-parse", "--is-inside-work-tree").strip()
    if inside != "true":
        raise LocalReviewError(f"not a git working tree: {path}")
    try:
        assert_safe_git_config(path)
    except GitError as exc:
        raise LocalReviewError(str(exc)) from exc
    return path


def _diff_text(repo: Path, base: str | None, staged: bool) -> str:
    if staged:
        return _git(repo, "diff", "--cached", "--no-color", "--no-ext-diff", "--no-textconv")
    if base:
        return _git(repo, "diff", "--no-color", "--no-ext-diff", "--no-textconv", f"{base}...HEAD")
    return _git(repo, "diff", "--no-color", "--no-ext-diff", "--no-textconv", "HEAD")


def _split_files(diff_text: str) -> list[tuple[str, str]]:
    """Split a unified diff into (path, hunks-text) pairs for changed files."""
    files: list[tuple[str, str]] = []
    for segment in _DIFF_SPLIT.split(diff_text):
        if not segment.strip():
            continue
        target = re.search(r"(?m)^\+\+\+ b/(.+)$", segment)
        hunks_at = segment.find("@@")
        if target is None or hunks_at == -1:
            # /dev/null targets (deletions) carry no added lines to review.
            continue
        files.append((target.group(1).strip(), segment[hunks_at:]))
    return files


def _file_stats(patch: str) -> tuple[int, int]:
    additions = deletions = 0
    for line in patch.splitlines():
        if line.startswith("+++") or line.startswith("---"):
            continue
        if line.startswith("+"):
            additions += 1
        elif line.startswith("-"):
            deletions += 1
    return additions, deletions


def _file_source(repo: Path, rel_path: str, mode: str) -> str | None:
    """Return the post-patch source for a Python file, or None if unavailable.

    Mirrors the PR reviewer's exact-SHA source check so quoted fixtures and
    docstrings are not flagged as real calls.
    """
    if not rel_path.lower().endswith(".py"):
        return None
    if mode == "staged":
        try:
            return _git(repo, "show", f":{rel_path}")
        except LocalReviewError:
            return None
    if mode == "base":
        try:
            return _git(repo, "show", f"HEAD:{rel_path}")
        except LocalReviewError:
            return None
    try:
        return (repo / rel_path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def review_local_diff(
    path: Path | str = ".",
    *,
    base: str | None = None,
    staged: bool = False,
    max_findings: int = 12,
) -> ReviewReport:
    """Review the local diff with the same heuristics as the PR reviewer.

    Args:
        path: repository (or any directory inside it).
        base: optional ref; reviews ``base...HEAD`` (merge-base) instead of
            the working tree against ``HEAD``.
        staged: review the index (``git diff --cached``) instead of the
            working tree.
        max_findings: cap on reported findings (defaults to 12, like the PR path).
    """
    repo = _resolve_repo(Path(path))
    mode = "staged" if staged else ("base" if base else "worktree")
    diff = _diff_text(repo, base, staged)
    if len(diff.encode("utf-8")) > _MAX_DIFF_BYTES:
        raise LocalReviewError(
            f"diff exceeds {_MAX_DIFF_BYTES // (1024 * 1024)} MiB; narrow it with --base or --staged"
        )
    head_sha = _git(repo, "rev-parse", "HEAD").strip()

    report = ReviewReport(
        repository=f"local/{repo.name}",
        number=0,
        head_sha=head_sha,
    )
    for path_str, patch in _split_files(diff):
        additions, deletions = _file_stats(patch)
        report.file_stats.append(
            {
                "filename": path_str,
                "status": "modified",
                "additions": additions,
                "deletions": deletions,
                "changes": additions + deletions,
            }
        )
        source = _file_source(repo, path_str, mode)
        if path_str.lower().endswith(".py") and source is None:
            report.incomplete_files.append(path_str)
            continue
        try:
            report.findings.extend(inspect_patch(path_str, patch, file_source=source))
        except (SyntaxError, ValueError):
            report.incomplete_files.append(path_str)

    seen: set[str] = set()
    unique: list[ReviewFinding] = []
    for finding in report.findings:
        if finding.fingerprint not in seen:
            seen.add(finding.fingerprint)
            unique.append(finding)
    report.omitted_findings = max(0, len(unique) - max(0, max_findings))
    report.findings = unique[:max(0, max_findings)]
    report.walkthrough = build_walkthrough(
        report.repository, 0, head_sha, report.file_stats, report.findings, report.incomplete_files,
        report.omitted_findings,
    )
    return report
