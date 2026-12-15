"""Conservative PR diff review with verified GitHub line anchoring.

No PR code is executed. Rules surface *potential* risks, not proven defects.
Comment publication is opt-in and bound to the exact observed PR head.
"""

from __future__ import annotations

import ast
import base64
import binascii
import hashlib
import re
from dataclasses import dataclass, field
from typing import Any, Protocol
from urllib.parse import quote

from autofix_os.github.api import GitHubAPIError

_REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_SHA = re.compile(r"^[0-9a-fA-F]{40}$")
_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
_MARKER = re.compile(r"<!-- repofix-review:v1:([0-9a-f]{32}) -->")
_LIMIT_FILES = 300
_LIMIT_COMMENTS = 1000
_LIMIT_FINDINGS = 12
_MAX_PATCH_BYTES = 128 * 1024
_MAX_SOURCE_BYTES = 256 * 1024
_WALKTHROUGH_FILE_ROWS = 20
_CHECK_RUN_NAME = "codemend/review"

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


_SEVERITY_RANK = {"low": 0, "medium": 1, "high": 2, "critical": 3}
_BLOCK_RANK = {"never": 4, **_SEVERITY_RANK}
_RULE_SEVERITY = {
    "python-eval": "medium",
    "python-shell": "medium",
    "javascript-eval": "medium",
}


@dataclass(frozen=True)
class ReviewFinding:
    rule_id: str
    path: str
    line: int
    title: str
    explanation: str
    fingerprint: str
    severity: str = "medium"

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
    file_stats: list[dict[str, Any]] = field(default_factory=list)
    walkthrough: str = ""
    review_posted: bool = False
    check_run_posted: bool = False
    check_run_error: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "repository": self.repository,
            "pr_number": self.number,
            "head_sha": self.head_sha,
            "status": "partial_review" if self.incomplete_files else "limited_review",
            "scope": "changed-line heuristic checks; no code execution or AI verification",
            "potential_findings": [
                {
                    "rule": x.rule_id,
                    "path": x.path,
                    "line": x.line,
                    "title": x.title,
                    "severity": x.severity,
                }
                for x in self.findings
            ],
            "incomplete_files": self.incomplete_files,
            "files_reviewed": len(self.file_stats),
            "walkthrough": self.walkthrough,
            "previously_posted": self.previously_posted,
            "posted": self.posted,
            "publish_requested": self.publish_requested,
            "review_posted": self.review_posted,
            "check_run_posted": self.check_run_posted,
            "check_run_error": self.check_run_error,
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
    return ReviewFinding(
        rule_id,
        path,
        line,
        title,
        explanation,
        digest,
        severity=_RULE_SEVERITY.get(rule_id, "medium"),
    )


def apply_severity_floor(
    findings: list[ReviewFinding], severity_floor: str
) -> list[ReviewFinding]:
    """Drop findings below ``severity_floor``; raise on an unknown floor."""
    if severity_floor not in _SEVERITY_RANK:
        raise ValueError("severity_floor must be one of: " + ", ".join(_SEVERITY_RANK))
    floor_rank = _SEVERITY_RANK[severity_floor]
    return [f for f in findings if _SEVERITY_RANK.get(f.severity, 1) >= floor_rank]


def render_review_body(
    repository: str,
    number: int,
    head_sha: str,
    file_stats: list[dict[str, Any]],
    findings: list[ReviewFinding],
    incomplete_files: list[str],
    *,
    walkthrough: bool = True,
) -> str:
    """Return the walkthrough, or a compact summary when walkthroughs are off."""
    if walkthrough:
        return build_walkthrough(
            repository, number, head_sha, file_stats, findings, incomplete_files
        )
    title = f"{repository}#{number}" if number else repository
    files = len({str(f.get("filename")) for f in file_stats})
    return (
        f"## CodeMend advisory review - `{title}` @ `{head_sha[:12]}`\n\n"
        f"**{len(findings)} potential finding(s)** across {files} file(s); "
        f"{len(incomplete_files)} file(s) could not be reviewed. "
        "Heuristic changed-line review; no code was executed and no model verified it. "
        "Human review is required.\n\n"
        "<!-- repofix-review:v1:walkthrough -->"
    )


def build_walkthrough(
    repository: str,
    number: int,
    head_sha: str,
    file_stats: list[dict[str, Any]],
    findings: list[ReviewFinding],
    incomplete_files: list[str],
) -> str:
    """Render the markdown body for the single batched review.

    Deterministic and model-free: file table, finding tally and an explicit
    coverage disclosure. Contains no source excerpts.
    """
    title = f"{repository}#{number}" if number else repository
    lines = [
        f"## CodeMend advisory review - `{title}` @ `{head_sha[:12]}`",
        "",
    ]
    if file_stats:
        total_adds = sum(int(f.get("additions") or 0) for f in file_stats)
        total_dels = sum(int(f.get("deletions") or 0) for f in file_stats)
        lines += [
            f"**{len(file_stats)} file(s) changed** (+{total_adds}/-{total_dels}).",
            "",
            "| File | + | - |",
            "| --- | ---: | ---: |",
        ]
        ranked = sorted(
            file_stats, key=lambda f: int(f.get("changes") or 0), reverse=True
        )[:_WALKTHROUGH_FILE_ROWS]
        for entry in ranked:
            name = str(entry.get("filename", "?")).replace("|", "\\|")
            adds = int(entry.get("additions") or 0)
            dels = int(entry.get("deletions") or 0)
            lines.append(f"| `{name}` | {adds} | {dels} |")
        if len(file_stats) > _WALKTHROUGH_FILE_ROWS:
            lines.append(f"| ...and {len(file_stats) - _WALKTHROUGH_FILE_ROWS} more | | |")
        lines.append("")
    if findings:
        tally: dict[str, int] = {}
        for finding in findings:
            tally[finding.rule_id] = tally.get(finding.rule_id, 0) + 1
        summary = ", ".join(f"{count}x `{rule}`" for rule, count in sorted(tally.items()))
        lines.append(f"**Potential findings (changed lines only):** {summary}.")
    else:
        lines.append("**Potential findings (changed lines only):** none matched by the heuristics.")
    if incomplete_files:
        lines.append(
            f"**Coverage:** {len(incomplete_files)} file(s) could not be reviewed "
            "(no patch or unsupported content) - this is not a clean bill of health."
        )
    lines += [
        "",
        "This is a heuristic changed-line review. No code was executed and no model",
        "verified the findings. Confirm in context before acting; human review is required.",
        "",
        "<!-- repofix-review:v1:walkthrough -->",
    ]
    return "\n".join(lines)


def _python_rule_ids(text: str) -> set[str]:
    """Parse a single added Python line as syntax, never execute it.

    Lines that cannot be parsed alone are conservatively skipped. This
    avoids flagging quoted test fixtures and rule-description strings.
    """
    stripped = text.strip().lstrip("\ufeff")
    if not stripped:
        return set()
    try:
        tree = ast.parse(stripped)
    except SyntaxError:
        try:
            tree = ast.parse("def _review_context():\n    " + stripped)
        except SyntaxError:
            return set()

    matched: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Name) and node.func.id == "eval":
            matched.add("python-eval")
        if (
            isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "subprocess"
            and node.func.attr in {"run", "Popen", "call", "check_call", "check_output"}
            and any(
                keyword.arg == "shell"
                and isinstance(keyword.value, ast.Constant)
                and keyword.value.value is True
                for keyword in node.keywords
            )
        ):
            matched.add("python-shell")
    return matched


def _python_file_rule_lines(source: str) -> set[tuple[int, str]]:
    """Extract real call nodes from the exact PR-head Python file, without running it."""
    # A leading UTF-8 BOM is legal in Python source, but compile() rejects it.
    # Strip only the BOM character; it rides line 1, so line numbers are unchanged.
    if source.startswith("\ufeff"):
        source = source[1:]
    tree = ast.parse(source)
    matches: set[tuple[int, str]] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Name) and node.func.id == "eval":
            matches.add((node.lineno, "python-eval"))
        if (
            isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "subprocess"
            and node.func.attr in {"run", "Popen", "call", "check_call", "check_output"}
        ):
            for keyword in node.keywords:
                if (
                    keyword.arg == "shell"
                    and isinstance(keyword.value, ast.Constant)
                    and keyword.value.value is True
                ):
                    matches.add((keyword.value.lineno, "python-shell"))
    return matches


def _pr_head_source(client: ReviewAPI, repository: str, path: str, sha: str) -> str | None:
    """Fetch UTF-8 source by exact SHA; return None for unsupported source formats."""
    if not path or path.startswith("/") or ".." in path.split("/"):
        return None
    escaped_path = quote(path, safe="/")
    data = client.request(
        "GET", f"repos/{repository}/contents/{escaped_path}?ref={sha}"
    ).body
    content = data.get("content")
    if data.get("encoding") != "base64" or not isinstance(content, str):
        return None
    try:
        encoded = "".join(content.split()).encode("ascii")
        if len(encoded) > (_MAX_SOURCE_BYTES * 4 // 3) + 8:
            return None
        decoded = base64.b64decode(encoded, validate=True)
        if len(decoded) > _MAX_SOURCE_BYTES:
            return None
        return decoded.decode("utf-8")
    except (UnicodeError, ValueError, binascii.Error):
        return None


_DIRECT_JS_EVAL = re.compile(
    r"^(?:(?:return|await)\s+|(?:const|let|var)\s+[\w$]+\s*=\s*|[\w$]+\s*=\s*)?eval\s*\("
)


def inspect_patch(
    path: str, patch: str, *, file_source: str | None = None
) -> list[ReviewFinding]:
    """Rules inspect added lines only; Python syntax is parsed without execution."""
    if not path or path.startswith("/") or ".." in path.split("/"):
        return []
    suffix = path.rsplit(".", 1)[-1].lower()
    added = _added_lines(patch)
    full_rules: set[tuple[int, str]] | None = None
    if suffix == "py" and file_source is not None:
        source_lines = file_source.splitlines()
        for line_number, text in added:
            if line_number < 1 or line_number > len(source_lines):
                raise ValueError("PR patch line is outside exact-head source")
            if source_lines[line_number - 1] != text:
                raise ValueError("PR patch does not match exact-head source")
        full_rules = _python_file_rule_lines(file_source)

    findings: list[ReviewFinding] = []
    for line_number, text in added:
        if text.lstrip().startswith(("#", "//", "*", "/*")):
            continue
        if suffix == "py":
            matched_rules = (
                {rule_id for source_line, rule_id in full_rules if source_line == line_number}
                if full_rules is not None
                else _python_rule_ids(text)
            )
        elif suffix in {"js", "jsx", "ts", "tsx", "mjs", "cjs"}:
            # Narrow direct-call heuristic; no claim of complete JS parsing.
            matched_rules = {"javascript-eval"} if _DIRECT_JS_EVAL.search(text.strip()) else set()
        else:
            continue
        for rule in _RULES:
            if rule[0] in matched_rules:
                findings.append(_finding(rule, path, line_number, text))
    return findings


def review_pull_request(
    client: ReviewAPI,
    repository: str,
    number: int,
    *,
    publish: bool = False,
    max_findings: int | None = None,
    severity_floor: str = "low",
    block_on: str = "never",
    walkthrough: bool = True,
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
        if isinstance(path, str):
            report.file_stats.append(
                {
                    "filename": path,
                    "status": status if isinstance(status, str) else "modified",
                    "additions": file.get("additions") if isinstance(file.get("additions"), int) else 0,
                    "deletions": file.get("deletions") if isinstance(file.get("deletions"), int) else 0,
                    "changes": file.get("changes") if isinstance(file.get("changes"), int) else 0,
                }
            )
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
        source: str | None = None
        if path.endswith(".py") and (
            re.search(r"\beval\s*\(", patch)
            or re.search(r"\bshell\s*=\s*True\b", patch)
        ):
            # A changed line could be a docstring or quoted fixture. Inspect
            # the full file AST at the pinned commit before suggesting a fix.
            source = _pr_head_source(client, repository, path, sha)
            if source is None:
                report.incomplete_files.append(path)
                continue
        try:
            report.findings.extend(inspect_patch(path, patch, file_source=source))
        except (SyntaxError, ValueError):
            report.incomplete_files.append(path)

    if block_on not in _BLOCK_RANK:
        raise ValueError("block_on must be one of: " + ", ".join(_BLOCK_RANK))
    report.findings = list({finding.fingerprint: finding for finding in report.findings}.values())
    report.findings = apply_severity_floor(report.findings, severity_floor)
    limit = max_findings if max_findings is not None else _LIMIT_FINDINGS
    report.findings = report.findings[: max(0, limit)]
    comments = _items(client, f"{base_path}/comments", cap=_LIMIT_COMMENTS)
    seen = {
        marker
        for comment in comments
        if isinstance(comment.get("body"), str)
        for marker in _MARKER.findall(comment["body"])
    }
    report.previously_posted = sum(f.fingerprint in seen for f in report.findings)
    report.walkthrough = render_review_body(
        repository,
        number,
        sha,
        report.file_stats,
        report.findings,
        report.incomplete_files,
        walkthrough=walkthrough,
    )

    if not publish:
        return report
    new_findings = [f for f in report.findings if f.fingerprint not in seen]
    if not new_findings:
        # Nothing new to say: stay silent rather than post an empty review.
        return report
    # One revalidation, then one batched write: the review is atomic, so a
    # head that moved mid-run can never split old and new comments.
    live = client.request("GET", base_path).body
    live_head = live.get("head")
    if (
        live.get("state") != "open"
        or not isinstance(live_head, dict)
        or live_head.get("sha") != sha
    ):
        raise GitHubAPIError("PR head changed during review; refusing to post")
    review_body = {
        "body": report.walkthrough,
        "event": "COMMENT",
        "commit_id": sha,
        "comments": [
            {"path": f.path, "line": f.line, "side": "RIGHT", "body": f.comment_body}
            for f in new_findings
        ],
    }
    result = client.request("POST", f"{base_path}/reviews", body=review_body)
    if result.status not in (200, 201):
        raise GitHubAPIError("GitHub did not confirm the review was created")
    report.posted = len(new_findings)
    report.review_posted = True
    blocking = block_on != "never" and any(
        _SEVERITY_RANK.get(f.severity, 1) >= _SEVERITY_RANK[block_on] for f in report.findings
    )
    check_body = {
        "name": _CHECK_RUN_NAME,
        "head_sha": sha,
        "status": "completed",
        "conclusion": "failure" if blocking else "neutral",
        "output": {
            "title": "CodeMend advisory review",
            "summary": (
                f"{len(report.findings)} potential finding(s) across "
                f"{len({f.path for f in report.findings})} file(s); "
                f"{len(report.incomplete_files)} file(s) could not be reviewed. "
                "Advisory only; no code was executed."
            ),
        },
    }
    try:
        check = client.request("POST", f"repos/{repository}/check-runs", body=check_body)
        if check.status not in (200, 201):
            raise GitHubAPIError(f"GitHub did not confirm the check run (HTTP {check.status})")
    except GitHubAPIError as exc:
        # The review is already public at this point; a refused check run must not
        # fail the command. Personal OAuth tokens cannot create check runs at all
        # (HTTP 403: only GitHub App credentials may) — record the miss instead.
        report.check_run_error = str(exc)
    else:
        report.check_run_posted = True
    return report
