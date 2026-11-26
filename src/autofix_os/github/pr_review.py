"""Conservative PR diff review with verified GitHub line anchoring.

No PR code is executed. Rules surface *potential* risks, not proven defects.
Comment publication is opt-in and bound to the exact observed PR head.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any, Protocol

from autofix_os.github.api import GitHubAPIError

_REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_SHA = re.compile(r"^[0-9a-fA-F]{40}$")
_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
_MARKER = re.compile(r"<!-- repofix-review:v1:([0-9a-f]{32}) -->")
_LIMIT_FILES = 300
_LIMIT_COMMENTS = 1000
_LIMIT_FINDINGS = 12
_MAX_PATCH_BYTES = 128 * 1024

_RULES: tuple[tuple[str, re.Pattern[str], str, str], ...] = (
    (
        "python-eval",
        re.compile(r"\beval\s*\("),
        "Review dynamic Python evaluation",
        "This added Python line invokes eval(). Verify that its input cannot be "
        "controlled by an untrusted source. This is a potential risk, not a confirmed vulnerability.",
    ),
    (
        "python-shell",
        re.compile(r"\bshell\s*=\s*True\b"),
        "Review shell command execution",
        "This added Python line enables shell execution. Check how command arguments "
        "are constructed and whether any untrusted input reaches the shell.",
    ),
    (
        "javascript-eval",
        re.compile(r"\beval\s*\("),
        "Review dynamic JavaScript evaluation",
        "This added JavaScript/TypeScript line invokes eval(). Confirm that its input "
        "is trusted; this rule has not proved an exploit.",
    ),
)


class ReviewAPI(Protocol):
    def request(self, method: str, path: str, *, body: dict[str, Any] | None = None) -> Any: ...


@dataclass(frozen=True)
class ReviewFinding:
    rule_id: str
    path: str
    line: int
    title: str
    explanation: str
    fingerprint: str

    @property
    def comment_body(self) -> str:
        return (
            f"**RepoFix review · potential issue** — {self.title}\n\n"
            f"{self.explanation}\n\n"
            "Only the changed line was examined. Confirm the surrounding code before acting.\n\n"
            f"<!-- repofix-review:v1:{self.fingerprint} -->"
        )


@dataclass
class ReviewReport:
    repository: str
    number: int
    head_sha: str
    findings: list[ReviewFinding] = field(default_factory=list)
    incomplete_files: list[str] = field(default_factory=list)
    previously_posted: int = 0
    posted: int = 0
    publish_requested: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "repository": self.repository,
            "pr_number": self.number,
            "head_sha": self.head_sha,
            "status": "partial_review" if self.incomplete_files else "limited_review",
            "scope": "changed-line heuristic checks; no code execution or AI verification",
            "potential_findings": [
                {"rule": x.rule_id, "path": x.path, "line": x.line, "title": x.title}
                for x in self.findings
            ],
            "incomplete_files": self.incomplete_files,
            "previously_posted": self.previously_posted,
            "posted": self.posted,
            "publish_requested": self.publish_requested,
        }


def _slug(repository: str, number: int) -> str:
    parts = repository.split("/")
    if not _REPO.fullmatch(repository) or any(p in (".", "..") for p in parts):
        raise ValueError("repository must be a valid owner/name slug")
    if not isinstance(number, int) or not 0 < number < 1_000_000_000:
        raise ValueError("PR number must be a positive integer")
    return f"repos/{repository}/pulls/{number}"


def _items(client: ReviewAPI, path: str, *, cap: int) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    pages = cap // 100
    for page in range(1, pages + 1):
        response = client.request("GET", f"{path}?per_page=100&page={page}")
        data = response.body.get("data")
        if not isinstance(data, list) or any(not isinstance(item, dict) for item in data):
            raise GitHubAPIError("GitHub returned an invalid paginated response")
        items.extend(data)
        if len(data) < 100:
            return items
    raise GitHubAPIError("GitHub pagination limit reached; review refuses incomplete listing")


def _added_lines(patch: str) -> list[tuple[int, str]]:
    """Map only '+' diff lines to their right-hand GitHub line numbers."""
    right: int | None = None
    lines: list[tuple[int, str]] = []
    for text in patch.splitlines():
        match = _HUNK.match(text)
        if match:
            right = int(match.group(1))
        elif right is None:
            continue
        elif text.startswith("+"):
            lines.append((right, text[1:]))
            right += 1
        elif text.startswith(" "):
            right += 1
        elif text.startswith("-") or text.startswith("\\"):
            continue
    return lines


def _finding(rule: tuple[str, re.Pattern[str], str, str], path: str, line: int, text: str) -> ReviewFinding:
    rule_id, _, title, explanation = rule
    canonical = " ".join(text.strip().split())
    digest = hashlib.sha256(
        f"{rule_id}\0{path}\0{canonical}".encode("utf-8", "replace")
    ).hexdigest()[:32]
    return ReviewFinding(rule_id, path, line, title, explanation, digest)


def inspect_patch(path: str, patch: str) -> list[ReviewFinding]:
    """Rules inspect added lines only, excluding comments and test fixtures."""
    if not path or path.startswith("/") or ".." in path.split("/"):
        return []
    suffix = path.rsplit(".", 1)[-1].lower()
    rules = (
        _RULES[:2] if suffix == "py"
        else _RULES[2:] if suffix in {"js", "jsx", "ts", "tsx", "mjs", "cjs"} else ()
    )
    findings: list[ReviewFinding] = []
    for line_number, text in _added_lines(patch):
        if text.lstrip().startswith(("#", "//", "*", "/*")):
            continue
        for rule in rules:
            if rule[1].search(text):
                findings.append(_finding(rule, path, line_number, text))
    return findings


def review_pull_request(
    client: ReviewAPI, repository: str, number: int, *, publish: bool = False
) -> ReviewReport:
    """Review GitHub PR metadata and diff, optionally publish bounded inline comments.

    No checkout, code execution, branch pushes, merges or default-branch changes.
    Existing comment markers are checked before posting. A changed head fails closed.
    """
    base_path = _slug(repository, number)
    pr = client.request("GET", base_path).body
    if pr.get("state") != "open":
        raise GitHubAPIError("PR is not open; review refused")
    head = pr.get("head")
    sha = head.get("sha") if isinstance(head, dict) else None
    if not isinstance(sha, str) or not _SHA.fullmatch(sha):
        raise GitHubAPIError("PR did not provide an exact head SHA")
    if pr.get("changed_files", 0) > _LIMIT_FILES:
        raise GitHubAPIError("PR exceeds safe changed-file review limit")

    report = ReviewReport(repository, number, sha, publish_requested=publish)
    files = _items(client, f"{base_path}/files", cap=_LIMIT_FILES)
    for file in files:
        path = file.get("filename")
        patch = file.get("patch")
        status = file.get("status")
        if status == "removed":
            continue
        if not isinstance(path, str):
            raise GitHubAPIError("PR file is missing a path")
        if not isinstance(patch, str) or len(patch.encode("utf-8")) > _MAX_PATCH_BYTES:
            report.incomplete_files.append(path)
            continue
        if not _HUNK.search(patch):
            report.incomplete_files.append(path)
            continue
        report.findings.extend(inspect_patch(path, patch))

    report.findings = list({finding.fingerprint: finding for finding in report.findings}.values())
    report.findings = report.findings[:_LIMIT_FINDINGS]
    comments = _items(client, f"{base_path}/comments", cap=_LIMIT_COMMENTS)
    seen = {
        marker
        for comment in comments
        if isinstance(comment.get("body"), str)
        for marker in _MARKER.findall(comment["body"])
    }
    report.previously_posted = sum(f.fingerprint in seen for f in report.findings)

    if not publish:
        return report
    # Always validate before any write, even if no findings. Revalidate immediately
    # before each POST to avoid attaching a stale line to a newer commit.
    for finding in report.findings:
        if finding.fingerprint in seen:
            continue
        live = client.request("GET", base_path).body
        live_head = live.get("head")
        if (
            live.get("state") != "open"
            or not isinstance(live_head, dict)
            or live_head.get("sha") != sha
        ):
            raise GitHubAPIError("PR head changed during review; refusing stale inline comments")
        result = client.request(
            "POST",
            f"{base_path}/comments",
            body={
                "body": finding.comment_body,
                "commit_id": sha,
                "path": finding.path,
                "line": finding.line,
                "side": "RIGHT",
            },
        )
        if result.status not in (200, 201):
            raise GitHubAPIError("GitHub did not confirm inline comment creation")
        seen.add(finding.fingerprint)
        report.posted += 1
    return report
